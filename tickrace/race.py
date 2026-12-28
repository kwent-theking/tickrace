"""Runs one server through one event and measures it from the outside.

No number comes from a server's own reports. CPU time and memory are read from the operating system, and the
rest is what the players see arriving over the network.
"""

import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

SEED = "-4172144997902289642"
CLOCK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")

# What each event does. `warmup` runs before the measured `seconds`: Java needs it to reach its speed.
EVENTS = {
    "start": {"title": "Start", "bots": 1, "move": "stand", "warmup": 0, "seconds": 10},
    "explore": {"title": "New land", "bots": 24, "move": "explore", "warmup": 15, "seconds": 30},
    "crowd": {"title": "Crowd", "bots": 100, "move": "walk", "warmup": 20, "seconds": 30},
    "mobs": {"title": "Mobs", "bots": 1, "move": "stand", "warmup": 15, "seconds": 30, "mobs": 2000},
}
HERD = (("cow", 4), ("sheep", 2), ("pig", 2), ("zombie", 2))


class Failed(Exception):
    """This server could not finish this event; the reason goes into the results."""


def tree(root):
    """The process and everything it started: [(pid, CPU seconds)]."""
    children, cpu = {}, {}
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            f = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        children.setdefault(int(f[1]), []).append(int(p))
        cpu[int(p)] = (int(f[11]) + int(f[12])) / CLOCK
    out, todo = [], [root]
    while todo:
        p = todo.pop()
        if p in cpu:
            out.append((p, cpu[p]))
        todo += children.get(p, [])
    return out


def memory(pids):
    """Resident memory in MB."""
    pages = 0
    for p in pids:
        try:
            pages += int(Path(f"/proc/{p}/statm").read_text().split()[1])
        except OSError:
            pass
    return pages * PAGE / 1e6


def varint(n):
    out = b""
    while n > 127:
        out += bytes([n & 127 | 128])
        n >>= 7
    return out + bytes([n])


def status(port):
    """The answer to a server-list ping: what the multiplayer screen would show."""
    def read_varint(f):
        n = shift = 0
        while True:
            b = f.read(1)
            if not b:
                raise OSError("closed")
            n |= (b[0] & 127) << shift
            shift += 7
            if b[0] < 128:
                return n
    with socket.create_connection(("127.0.0.1", port), 2) as s:
        s.settimeout(2)
        hello = varint(0) + varint(0) + varint(9) + b"127.0.0.1" + struct.pack(">H", port) + varint(1)
        s.sendall(varint(len(hello)) + hello + b"\x01\x00")
        f = s.makefile("rb")
        read_varint(f)
        read_varint(f)
        return json.loads(f.read(read_varint(f)))


def cores():
    """(for the server, for the bots): the bots get cores of their own, so they never slow the server down."""
    own = sorted(os.sched_getaffinity(0))
    n = max(1, len(own) // 4)
    if len(own) < 3:
        raise SystemExit("A race needs at least 3 CPU cores: some for the server and one for the players.")
    return own[:-n], own[-n:]


class Running:
    """A started server."""

    def __init__(self, server, installed, folder, log):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        self.folder = folder
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        command, env = server.prepare(installed, folder, self.port, SEED)
        # A server is somebody else's program: it gets no tokens of the machine it runs on.
        own = {k: v for k, v in os.environ.items() if not re.match(r"GITHUB_|ACTIONS_|.*TOKEN|.*SECRET", k)}
        self.cores = cores()[0]
        self.log = open(log, "wb")
        self.began = time.monotonic()
        self.process = subprocess.Popen(
            command, cwd=folder, env={**own, **env}, stdin=subprocess.PIPE, stdout=self.log,
            stderr=subprocess.STDOUT, start_new_session=True,
            preexec_fn=lambda: os.sched_setaffinity(0, self.cores))
        self.peak = 0.0
        self.watching = True
        self.watcher = threading.Thread(target=self.watch, daemon=True)
        self.watcher.start()

    def watch(self):
        while self.watching:
            self.peak = max(self.peak, self.use()[1])
            time.sleep(0.25)

    def use(self):
        """(CPU seconds so far, MB of memory now)"""
        all_ = tree(self.process.pid)
        return sum(c for _, c in all_), memory(p for p, _ in all_)

    def wait(self, patience=240):
        """Waits until the server answers a ping; returns its answer and the seconds since its start."""
        while time.monotonic() - self.began < patience:
            if self.process.poll() is not None:
                raise Failed(f"it stopped while starting (exit code {self.process.returncode})")
            try:
                return status(self.port), time.monotonic() - self.began
            except (OSError, ValueError):
                time.sleep(0.02)
        raise Failed(f"it did not start within {patience} seconds")

    def say(self, line):
        try:
            self.process.stdin.write((line + "\n").encode())
            self.process.stdin.flush()
        except OSError:
            raise Failed("its console is closed") from None

    def close(self):
        self.watching = False
        self.watcher.join()
        pids = [p for p, _ in tree(self.process.pid)]
        for p in reversed(pids):
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        self.process.wait()
        self.log.close()
        shutil.rmtree(self.folder, ignore_errors=True)


class Bots:
    """The players: one `race-bots play`, driven over its stdin and stdout."""

    def __init__(self, exe, server, protocol, ids, event, dump=None, extra=()):
        command = [exe, "play", "--port", server.port, "--protocol", protocol, "--ids", ids, "--bots", event["bots"],
                   "--move", event["move"], "--warmup", event["warmup"], "--seconds", event["seconds"]]
        if dump:
            command += ["--dump", dump]
        command += extra
        mine = cores()[1]
        self.process = subprocess.Popen(
            list(map(str, command)), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            preexec_fn=lambda: os.sched_setaffinity(0, mine))

    def line(self, start=""):
        text = self.process.stdout.readline()
        if not text or not text.startswith(start):
            raise Failed("the players failed: " + (self.process.stderr.read().strip() or repr(text))[-300:])
        return text.strip()

    def say(self, text):
        self.process.stdin.write(text + "\n")
        self.process.stdin.flush()

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate()


def herd(server, bots, home, count):
    """A lit, walled platform above the first player, and the animals on it."""
    x, y, z = (int(float(v)) for v in home)
    y += 12
    server.say("op Racer0")
    time.sleep(1)
    bots.say("/gamerule minecraft:spawn_mobs false")
    box = f"{x - 24} {{}} {z - 24} {x + 24} {{}} {z + 24} minecraft:{{}}"
    for low, high, block in ((y - 1, y + 5, "air"), (y - 1, y - 1, "stone"), (y + 5, y + 5, "stone")):
        bots.say("/fill " + box.format(low, high, block))
    for wall in (f"{x - 24} {y} {z - 24} {x - 24} {y + 4} {z + 24}", f"{x + 24} {y} {z - 24} {x + 24} {y + 4} {z + 24}",
                 f"{x - 24} {y} {z - 24} {x + 24} {y + 4} {z - 24}", f"{x - 24} {y} {z + 24} {x + 24} {y + 4} {z + 24}"):
        bots.say(f"/fill {wall} minecraft:glass")
    kinds = [kind for kind, n in HERD for _ in range(n)]
    for i in range(count):
        # Evenly over the platform: a step of 17 through its 46 x 46 inner blocks never lands twice on one.
        spot = i * 17 % (46 * 46)
        bots.say(f"/summon minecraft:{kinds[i % len(kinds)]} {x - 23 + spot % 46}.5 {y} {z - 23 + spot // 46}.5")
    time.sleep(count / 200 + 2)  # ten commands a tick


def race(server, installed, event_name, vanilla, bots_exe, work, dump=None, log=None):
    """One server, one event, one result."""
    event = EVENTS[event_name]
    running = Running(server, installed, Path(work) / "run", log or os.devnull)
    bots = None
    try:
        answer, ping_s = running.wait()
        protocol = answer["version"]["protocol"]
        minecraft = vanilla.for_protocol(protocol)
        ids, _ = vanilla.reports(minecraft)
        joined = time.monotonic()
        bots = Bots(bots_exe, running, protocol, ids, event, dump)
        home = bots.line("ready").split()[1:]
        ready = time.monotonic()
        result = {"minecraft": minecraft, "ping_s": round(ping_s, 3), "playable_s": round(ping_s + ready - joined, 3)}
        if event.get("mobs"):
            herd(running, bots, home, event["mobs"])
        bots.say("go")
        bots.line("measuring")
        cpu, _ = running.use()
        players = sum(c for _, c in tree(bots.process.pid))
        began = time.monotonic()
        running.peak = 0.0
        rss = []
        done = []
        reader = threading.Thread(target=lambda: done.append(bots.process.stdout.readline()))
        reader.start()
        while reader.is_alive():
            rss.append(running.use()[1])
            reader.join(0.5)
        took = time.monotonic() - began
        cpu = running.use()[0] - cpu
        players = sum(c for _, c in tree(bots.process.pid)) - players
        if done != ["measured\n"]:
            raise Failed("the players failed: " + bots.process.stderr.read().strip()[-300:])
        seen = json.loads(bots.line("{"))
        if running.process.poll() is not None:
            raise Failed("it crashed during the event")
        result |= {"cpu_cores": round(cpu / took, 3), "ram_mb": round(sorted(rss)[len(rss) // 2]),
                   "ram_peak_mb": round(running.peak), "bots_busy": round(players / took / len(cores()[1]), 3), **seen}
        result["chunks_per_s"] = round(seen["new_chunks"] / seen["seconds"], 2)
        if seen["new_chunks"]:
            result["cpu_ms_per_chunk"] = round(cpu * 1000 / seen["new_chunks"], 2)
        if seen["ready"] < seen["bots"] or seen["lost"]:
            result["failed"] = (f"{seen['ready']} of {seen['bots']} players got into the world, {seen['lost']} were "
                                f"dropped" + (f" ({seen['reasons'][0]})" if seen["reasons"] else ""))
        return result
    except Failed as e:
        return {"failed": str(e)}
    finally:
        if bots:
            bots.close()
        running.close()


def match(bots_exe, one, two, air):
    """How much of a saved world equals another: 0 to 1, over blocks that aren't air in both."""
    out = subprocess.run([bots_exe, "compare", one, two, air], capture_output=True, text=True)
    if out.returncode:
        raise Failed(re.sub(r"\s+", " ", out.stderr)[-200:])
    d = json.loads(out.stdout)
    return {"chunks": d["chunks"], "same": round(d["same"] / d["blocks"], 6) if d["blocks"] else None}

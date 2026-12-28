"""The `tickrace` command."""

import argparse
import datetime
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

from . import race as racing
from .fetch import Vanilla, java
from .servers import ALL

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 1


def bots(work):
    """The players' program: the one built beside this file, built now if it isn't there yet."""
    exe = ROOT / "bots/target/release/race-bots"
    if shutil.which("cargo"):
        subprocess.run(["cargo", "build", "--release", "--locked", "--quiet"], cwd=ROOT / "bots", check=True)
    if not exe.exists():
        raise SystemExit("The players are a small Rust program: install Rust (https://rustup.rs), then try again.")
    copy = Path(work) / "race-bots"
    shutil.copy2(exe, copy)
    return copy.resolve()


def machine(heap):
    cpu = re.search(r"model name\s*: (.*)", Path("/proc/cpuinfo").read_text())
    ram = int(re.search(r"MemTotal:\s*(\d+)", Path("/proc/meminfo").read_text())[1]) / 1024 / 1024
    version = subprocess.run([java(), "-version"], capture_output=True, text=True).stderr
    server, players = racing.cores()
    return {"cpu": cpu[1] if cpu else platform.machine(), "server_cores": len(server), "bot_cores": len(players),
            "ram_gb": round(ram, 1), "system": platform.system() + " " + platform.release().split("-")[0],
            "java": re.search(r'version "([^"]+)', version)[1], "java_heap": heap,
            "where": os.environ.get("TICKRACE_WHERE", "")}


def middle(runs):
    """The median of every number over the rounds that worked, and how far apart the rounds were."""
    good = [r for r in runs if "failed" not in r]
    if not good:
        return None
    out = {}
    for key, value in good[0].items():
        if isinstance(value, (int, float)):
            values = [r[key] for r in good]
            out[key] = {"median": round(statistics.median(values), 4), "min": min(values), "max": max(values)}
    return out


def newest(names, work, heap):
    """The newest build of each server; an unreachable download page is noted, not fatal."""
    vanilla = Vanilla(work)
    found = {}
    for name in names:
        try:
            found[name] = ALL[name](work, vanilla, heap).latest()
        except Exception as e:
            found[name] = {"error": f"{type(e).__name__}: {e}"[:300]}
    return found


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    part.rename(path)


def run(args):
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    logs = work / "logs"
    logs.mkdir(exist_ok=True)
    names = args.servers.split(",") if args.servers else list(ALL)
    events = args.events.split(",") if args.events else list(racing.EVENTS)
    for wrong in [n for n in names if n not in ALL] + [e for e in events if e not in racing.EVENTS]:
        raise SystemExit(f"There is no server or event called {wrong}.")
    if not args.accept_eula:
        raise SystemExit("Running Minecraft servers needs your yes to Minecraft's licence: read "
                         "https://aka.ms/MinecraftEULA, then add --accept-eula.")
    use = {}
    for u in args.use or []:
        name, _, rest = u.partition("=")
        path, _, label = rest.partition("@")
        use[name] = (path, label or "own build")

    vanilla = Vanilla(work)
    exe = bots(work)
    report = {"format": FORMAT, "date": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
              "machine": machine(args.heap), "rounds": args.rounds, "seed": racing.SEED,
              "events": {e: racing.EVENTS[e] for e in events}, "servers": {}}
    ready = {}
    print("Fetching the servers", flush=True)
    for name in names:
        kind = ALL[name]
        server = kind(work, vanilla, args.heap)
        entry = {"title": kind.title, "language": kind.language, "home": kind.home, "note": kind.note}
        report["servers"][name] = entry
        try:
            if name in use:
                entry["build"] = use[name][1]
                installed = server.local(use[name][0])
            else:
                build = server.latest()
                entry["build"] = build["build"]
                entry["channel"] = build.get("channel")
                installed = server.install(build)
            entry["runs"] = {e: [] for e in events}
            ready[name] = (server, installed)
            print(f"  {kind.title}: {entry['build']}", flush=True)
        except Exception as e:
            entry["failed"] = f"could not be fetched: {type(e).__name__}: {e}"[:300]
            print(f"  {kind.title}: {entry['failed']}", flush=True)
    save(work / "installed.json", {name: str(path) for name, (_, path) in ready.items()})  # for video/make.py

    out = Path(args.out)

    def one(name, event, dump=None, tag=""):
        server, installed = ready[name]
        log = logs / f"{name}-{event}{tag}.log"
        try:
            return racing.race(server, installed, event, vanilla, exe, work, dump, log)
        except Exception as e:  # a server that breaks must not end the race for the others
            return {"failed": f"{type(e).__name__}: {e}"[:300]}

    for round_ in range(args.rounds):
        # Every other round runs backwards: a machine that slows down over time then hits everyone alike.
        order = list(ready) if round_ % 2 == 0 else list(ready)[::-1]
        for event in events:
            for name in order:
                r = one(name, event, tag=f"-{round_ + 1}")
                entry = report["servers"][name]
                entry["runs"][event].append(r)
                entry["minecraft"] = r.get("minecraft") or entry.get("minecraft")
                short = r.get("failed") or (f"{r['playable_s']} s to play, {r['tps_beat']:.1f} TPS, "
                                            f"{r['cpu_cores']} cores, {r['ram_mb']} MB, {r['new_chunks']} new chunks")
                print(f"round {round_ + 1} {event:8} {ALL[name].title:14} {short}", flush=True)
                entry["results"] = {e: middle(entry["runs"][e]) for e in events}
                save(out, report)

    if args.world:
        compare_worlds(report, ready, one, vanilla, exe, work, args.heap)
        save(out, report)
    if args.history:
        remember(report, Path(args.history))
    print(f"Written to {out}")


def compare_worlds(report, ready, one, vanilla, exe, work, heap):
    """How much of the world around the spawn is what vanilla makes from the same seed."""
    folder = work / "worlds"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    yardstick = {}

    def original(version, which=""):
        if (version, which) not in yardstick:
            server = ALL["vanilla"](work, vanilla, heap)
            file = folder / f"vanilla-{version}{which}"
            r = racing.race(server, vanilla.jar(version).resolve(), "start", vanilla, exe, work, file)
            if "failed" in r:
                raise racing.Failed("vanilla " + r["failed"])
            yardstick[version, which] = file
        return yardstick[version, which]

    for name in ready:
        entry = report["servers"][name]
        try:
            version = entry.get("minecraft")
            if not version:
                continue
            if name == "vanilla":  # against itself: how much differs from one start to the next
                file = original(version, "-again")
            else:
                file = folder / name
                r = one(name, "start", file, "-world")
                if "failed" in r:
                    raise racing.Failed(r["failed"])
            entry["world"] = racing.match(exe, original(version), file, vanilla.reports(version)[1])
        except racing.Failed as e:
            entry["world"] = {"failed": str(e)}
        print(f"world    {ALL[name].title:14} {entry['world']}", flush=True)
    shutil.rmtree(folder)


# What the history keeps of a race, for the charts over time.
KEEP = {"start": ("playable_s", "ram_mb"), "explore": ("chunks_per_s", "tps_beat"),
        "crowd": ("tps_beat", "cpu_cores", "ram_mb"), "mobs": ("tps_beat", "cpu_cores")}


def remember(report, path):
    history = json.loads(path.read_text()) if path.exists() else []
    line = {"date": report["date"], "cpu": report["machine"]["cpu"], "servers": {}}
    for name, s in report["servers"].items():
        results = s.get("results") or {}
        line["servers"][name] = {"build": s.get("build"), **{
            f"{event}.{key}": results[event][key]["median"]
            for event, keys in KEEP.items() if results.get(event) for key in keys if key in results[event]}}
    save(path, [*history, line])


def check(args):
    """Says which servers have a newer build than the last race. Exit code 0: there is something to race."""
    old = {}
    if Path(args.last).exists():
        old = {n: s.get("build") for n, s in json.loads(Path(args.last).read_text())["servers"].items()}
    fresh = False
    for name, build in newest(ALL, args.work, "4G").items():
        now = build.get("build")
        if now and now != old.get(name):
            fresh = True
            print(f"{name}: {old.get(name) or 'never raced'} -> {now}")
        elif not now:
            print(f"{name}: {build['error']}", file=sys.stderr)
    if not fresh:
        print("Nothing new.")
    sys.exit(0 if fresh else 3)


def due(args):
    """Is it time for the daily race? Exit code 0: yes. The limit is below a day, because GitHub starts late at times."""
    last = datetime.datetime.fromisoformat(json.loads(Path(args.last).read_text())["date"])
    hours = (datetime.datetime.now(datetime.UTC) - last).total_seconds() / 3600
    print(f"The last race was {hours:.1f} hours ago.")
    sys.exit(0 if hours >= args.hours else 3)


def main():
    p = argparse.ArgumentParser(prog="tickrace", description="The same race for every Minecraft server.")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="race the servers and write the results")
    r.add_argument("--servers", help="only these, comma-separated: " + ",".join(ALL))
    r.add_argument("--events", help="only these, comma-separated: " + ",".join(racing.EVENTS))
    r.add_argument("--rounds", type=int, default=3)
    r.add_argument("--heap", default="4G", help="memory for the Java servers (default 4G)")
    r.add_argument("--use", action="append", metavar="NAME=PATH[@LABEL]", help="race your own build of a server")
    r.add_argument("--out", default="results/latest.json")
    r.add_argument("--history", help="also add a line to this file")
    r.add_argument("--work", default="work", help="where downloads and worlds go")
    r.add_argument("--no-world", dest="world", action="store_false", help="skip comparing the worlds with vanilla's")
    r.add_argument("--accept-eula", action="store_true", help="you agree to https://aka.ms/MinecraftEULA")
    r.set_defaults(go=run)
    c = sub.add_parser("check", help="is there a newer build than in the last results?")
    c.add_argument("--last", default="results/latest.json")
    c.add_argument("--work", default="work")
    c.set_defaults(go=check)
    d = sub.add_parser("due", help="is it time for the daily race?")
    d.add_argument("--last", default="results/latest.json")
    d.add_argument("--hours", type=float, default=16, help="how old the last race must be (default 16)")
    d.set_defaults(go=due)
    args = p.parse_args()
    args.go(args)

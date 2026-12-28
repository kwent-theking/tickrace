"""Films replays in Horizon's client, on its own export clock: exactly 60 pictures for each second of the replay,
however long one takes to draw. Works without a graphics card."""

import json
import math
import os
import shutil
import signal
import socket
import subprocess
import threading
import time

FPS = 60
# The spawn of the race's world. Another seed needs other camera paths.
X, Z = -451, -440


def look(ms, place, at, turn=0):
    """A point of a camera path: [ms, x, y, z, yaw, pitch, field of view]"""
    dx, dy, dz = (at[i] - place[i] for i in range(3))
    return [ms, *place, math.degrees(math.atan2(-dx, dz)) % 360 + turn,
            math.degrees(math.atan2(-dy, math.hypot(dx, dz))), 70]


# film: (replay, width, height, render distance, camera path)
FILMS = {
    "title": ("wide", 2560, 1440, 40, [
        look(0, (X - 60, 86, Z - 110), (X + 10, 76, Z)), look(2600, (X - 30, 92, Z - 95), (X + 20, 76, Z + 10)),
        look(5200, (X + 10, 100, Z - 90), (X + 30, 76, Z + 20))]),
    "join": ("wide", 640, 720, 24, [
        look(0, (X, 73.6, Z), (X - 20, 74, Z - 30)), look(4000, (X, 73.6, Z), (X + 10, 74, Z - 30)),
        look(9000, (X, 73.6, Z), (X + 30, 74, Z))]),
    "crowd": ("crowd", 2560, 1440, 24, [
        look(0, (X + 2, 80, Z - 34), (X, 71, Z), -17), look(4500, (X + 14, 79, Z - 24), (X, 71, Z), -17),
        look(9200, (X + 26, 78, Z - 10), (X, 71, Z), -17)]),
    "mobs": ("mobs", 2560, 1440, 24, [
        look(0, (X - 34, 94, Z - 34), (X, 83, Z), -12), look(4500, (X - 10, 86.5, Z - 30), (X, 84, Z), -12),
        look(9200, (X + 16, 86, Z - 22), (X, 84, Z + 4), -12)]),
    "world-a": ("world-a", 2560, 1440, 24, [
        look(0, (X - 20, 170, Z + 130), (X + 10, 64, Z)), look(7600, (X + 60, 150, Z + 110), (X + 10, 64, Z))]),
    "end": ("wide", 2560, 1440, 40, [
        look(0, (X + 20, 120, Z + 120), (X, 90, Z - 60)), look(7200, (X - 10, 160, Z + 190), (X, 90, Z - 60))]),
    # From so high up that one block is two pixels, wherever it is.
    "map": ("wide", 2688, 2688, 40, [[ms, -448, 2000, -432, 180, 90, 2 * math.degrees(math.atan(672 / 1934))]
                                     for ms in (0, 100)]),
}
FILMS["world-b"] = ("world-b", *FILMS["world-a"][1:])
for _, _, _, _, path in FILMS.values():
    for a, b in zip(path, path[1:]):  # the short way round
        b[4] += 360 * round((a[4] - b[4]) / 360)


class Client:
    def __init__(self, exe, resources, folder, width, height, distance, extra):
        shutil.rmtree(folder, ignore_errors=True)
        self.game = folder / "game"
        self.game.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "ACTIONS_"))}
        for name in ("HORIZON_HOME", "HORIZON_LAUNCHER_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR",
                     "XDG_CACHE_HOME"):
            (folder / name).mkdir(mode=0o700)
            env[name] = str(folder / name)
        env |= {"HORIZON_NO_AUDIO": "1", "HORIZON_LAUNCHER_NO_SELF_UPDATE": "1"}
        clouds, fog = ("renderClouds:false\n", "fog:false\n") if extra else ("", "")
        (self.game / "options.txt").write_text(
            f"renderDistance:{distance}\nsimulationDistance:12\nmaxFps:260\nenableVsync:false\ntutorialStep:none\n"
            "onboardAccessibility:false\nchunkSectionFadeInTime:0.0\nentityDistanceScaling:5.0\nmipmapLevels:4\n"
            + clouds)
        (self.game / "horizon-graphics.txt").write_text(fog)
        (self.game / "horizon-export.txt").write_text(
            f"encoder={shutil.which('ffmpeg')}\nencoder_args=-c:v libx264 -preset superfast -crf 10 "
            "-pix_fmt yuv420p -g 30 -threads 2\n")
        self.socket = folder / "socket"
        self.log = folder / "client.log"
        with open(self.log, "w") as log:
            self.process = subprocess.Popen(
                ["xvfb-run", "-a", "-s", "-screen 0 1280x1440x24", exe, "--control-socket", self.socket, "--offscreen",
                 "--width", str(width), "--height", str(height), "--render-distance", str(distance), "--resources",
                 resources, "--game-dir", self.game],
                cwd=self.game, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)

    def ask(self, line, patience=600):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(patience)
            s.connect(str(self.socket))
            s.sendall((line + "\n").encode())
            answer = s.makefile("rb").readline()
        answer = json.loads(answer)
        if not answer.get("ok", True):
            raise RuntimeError(f"the client refused {line!r}: {answer.get('error')}")
        return answer

    def until(self, what, patience=300):
        end = time.monotonic() + patience
        while time.monotonic() < end:
            try:
                if what():
                    return
            except (OSError, ValueError):
                pass
            if self.process.poll() is not None:
                break
            time.sleep(0.2)
        raise RuntimeError("the client stopped or stood still:\n" + self.log.read_text()[-2000:])

    def close(self):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except OSError:
            pass
        self.process.wait()


def film(name, exe, resources, replays, scratch, out):
    """Films one of FILMS into `out`/NAME.mp4. Its first second is a warm-up, to be cut off."""
    replay, width, height, distance, path = FILMS[name]
    file = replays / f"{replay}.mcpr"
    facts = json.loads(file.with_suffix(".json").read_text())
    start, distance = facts["start_ms"], distance
    # A chunk is only drawn once all those around it are there: nearer to the end of the land it would wait forever.
    distance = min(distance, facts["radius"] - 3)
    began = time.monotonic()
    c = Client(exe, resources, scratch / name, width, height, distance, name == "map")
    try:
        c.until(lambda: c.ask("status").get("screen") == "title")
        c.ask(f"studio replay open {file}")
        c.until(lambda: c.ask("studio replay status").get("active"))
        c.ask("studio replay pause")
        c.ask(f"studio replay seek {start - 1000}")
        c.until(lambda: c.ask("status")["pending_chunks"] == 0)
        c.ask("camera pose %g %g %g %g %g --fov %g" % tuple(path[0][1:]))
        time.sleep(5)
        c.ask("studio replay resume")
        # Without --no-settle it waits until all the land is drawn.
        c.ask(f"export start shot --size {width}x{height} --fps {FPS} --hold --format encoder")
        done = 0

        def step(frames):
            nonlocal done
            done += frames
            c.ask(f"export step {frames}")

            def drawn():
                now = c.ask("export status")
                if now.get("state") != "running":
                    why = c.game / "exports/shot/export.json"
                    raise RuntimeError(f"the export stopped: {why.read_text()[-2000:] if why.exists() else now}")
                return now["frames_submitted"] >= done and now["queued"] == 0
            c.until(drawn, 1800)

        step(FPS // 2)
        time.sleep(15)
        step(FPS - FPS // 2)
        c.ask("camera path clear")
        for point in path:
            c.ask("camera path add %d %g %g %g %g %g --fov %g" % tuple(point))
        threading.Thread(target=lambda: c.ask("camera path play", 36000), daemon=True).start()
        time.sleep(0.5)
        step(round(path[-1][0] / 1000 * FPS))
        c.ask("export stop")
        c.until(lambda: not c.ask("export status").get("active"))
        out.mkdir(parents=True, exist_ok=True)
        shutil.move(c.game / "exports/shot/video.mp4", out / f"{name}.mp4")
    finally:
        c.close()
        shutil.rmtree(scratch / name, ignore_errors=True)
    print(f"filmed {name} in {time.monotonic() - began:.0f} s", flush=True)

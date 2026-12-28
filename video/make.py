"""Makes the film of the last race: python3 video/make.py [--work work] [--results results/latest.json]

Run it after `python3 -m tickrace run`, on the same machine: it uses the servers that raced. It records them once more,
films the recordings in Horizon's client, and draws the page video.html over that footage, picture by picture.
Besides what a race needs, it needs ffmpeg, xvfb, a Vulkan driver (Mesa's software one will do), Chrome, and Node with
playwright-core.
"""

import argparse
import base64
import datetime
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import camera  # noqa: E402
import record  # noqa: E402
import replay  # noqa: E402
from tickrace.fetch import Vanilla, download, get_json, java  # noqa: E402
from tickrace.servers import ALL  # noqa: E402

# How much of "New land" the film shows, and how many times faster.
LAND_SECONDS, LAND_SPEED = 22, 2.2


def client(tag, vanilla, version, work):
    """Horizon's client of the same nightly as the server in the race, and the game files it needs."""
    base = "https://dl.playhorizon.dev"
    folder = work / "client" / tag
    name = "horizon-linux-x86_64"
    if not (folder / "ready").exists():
        listed = json.loads(base64.b64decode(get_json(f"{base}/dist/releases.json")["payload"]))
        sha = next(f["sha256"] for t in listed["tags"] if t["tag"] == tag for f in t["files"]
                   if f["name"] == f"{name}.tar.gz")
        archive = download(f"{base}/{tag}/{name}.tar.gz", folder / "client.tar.gz", sha256=sha)
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")
        archive.unlink()
        files = vanilla.client_files(version, vanilla.dir / version / "launcher").resolve()
        subprocess.run([folder / name / "horizon-prepare", "--prepare", "--minecraft-dir", files, "--server-jar",
                        vanilla.jar(version).resolve(), "--output", folder / "prepared"], cwd=folder / name, check=True,
                       env={**os.environ, "HORIZON_HOME": str(folder / "home"),
                            "JAVA_HOME": str(Path(java()).resolve().parents[1])}, stdout=subprocess.DEVNULL)
        (folder / "ready").touch()
    return folder / name / "horizon-client", folder / "prepared"


def numbers(results, names, tapes, other):
    """What the page shows: the race's results, and what the recordings saw."""
    data = {"date": datetime.datetime.fromisoformat(results["date"]).strftime("%-d %B %Y"),
            "machine": results["machine"], "rounds": results["rounds"], "mobs": results["events"]["mobs"]["mobs"],
            "other": other, "servers": {}, "live": {}, "films": {},
            "land": {"L": LAND_SECONDS, "K": LAND_SPEED, "arrivals": {}, "at": {}, "home": {}}}
    for name in names:
        server = results["servers"][name]
        data["servers"][name] = {k: server.get(k) for k in ("title", "results", "world")}
        data["servers"][name]["failed"] = {e: sum("failed" in run for run in runs) for e, runs in server["runs"].items()}
        data["live"][name] = {}
        for event in ("crowd", "mobs"):
            run = json.loads((tapes / f"{name}-{event}/run.json").read_text())
            go = run["go"] - run["began"]
            data["live"][name][event] = [{**s, "t": round(s["t"] - go, 3)} for s in run["samples"]
                                         if -1 <= s["t"] - go <= 14]
        came = replay.Tape(tapes / f"{name}-explore").arrivals()
        new = [(p, t) for p, t in came if 0 <= t <= LAND_SECONDS]
        data["land"]["home"][name] = [v for p, t in came if t < 0 for v in p]
        data["land"]["at"][name] = [v for p, _ in new for v in p]
        data["land"]["arrivals"][name] = [round(t, 3) for _, t in new]
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--work", type=Path, default=Path("work"))
    p.add_argument("--results", type=Path, default=Path("results/latest.json"))
    p.add_argument("--out", type=Path, default=Path("work/film"), help="folder for the finished film")
    p.add_argument("--reuse", action="store_true", help="keep the recordings and films that are there already")
    args = p.parse_args()
    work, out = args.work.resolve(), args.out.resolve()
    tapes, replays, shots, page = (work / "film-parts" / n for n in ("tapes", "replays", "shots", "page"))
    if not args.reuse:
        shutil.rmtree(work / "film-parts", ignore_errors=True)
    for folder in (tapes, replays, shots, page, out):
        folder.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()

    def say(what):
        print(f"[{(time.monotonic() - began) / 60:5.1f} min] {what}", flush=True)

    results = json.loads(args.results.read_text())
    vanilla = Vanilla(work)
    installed = json.loads((work / "installed.json").read_text())
    events = ("start", "explore", "crowd", "mobs")
    racers = {n: (ALL[n](work, vanilla, results["machine"]["java_heap"]), Path(path)) for n, path in installed.items()
              if all((results["servers"][n].get("results") or {}).get(e) for e in events)}

    good_file = tapes / "good.json"
    if not good_file.exists():
        say("recording")
        subprocess.run(["cargo", "build", "--release", "--locked", "--quiet"], cwd=HERE / "recorder", check=True)
        exe = HERE / "recorder/target/release/race-bots"
        good_file.write_text(json.dumps(record.record_all(racers, vanilla, exe, work, tapes)))
    names = json.loads(good_file.read_text())
    if "horizon" not in names or len(names) < 2:
        raise SystemExit(f"Not enough recordings for a film: {names}")

    say("making replays")
    wide = replay.Tape(tapes / "horizon-wide")
    same = [n for n in names if json.loads((tapes / f"{n}-explore/run.json").read_text())["protocol"]
            == wide.run["protocol"]]
    # The world is compared with the server that is furthest from vanilla.
    alike = {n: (results["servers"][n].get("world") or {}).get("same") for n in same if n != "vanilla"}
    alike = {n: v for n, v in alike.items() if v is not None}
    other = min(alike, key=alike.get) if alike and "vanilla" in same else None
    if not (replays / "ready").exists():
        land = {}
        for tape in (wide, *(replay.Tape(tapes / f"{n}-explore") for n in same)):
            land = {**tape.land(), **land}
        replay.standing(wide, land, replays / "wide.mcpr")
        replay.scene(replay.Tape(tapes / "horizon-scene-crowd"), land, replays / "crowd.mcpr")
        replay.scene(replay.Tape(tapes / "horizon-mobs"), land, replays / "mobs.mcpr")
        if other:
            for letter, name in (("a", "vanilla"), ("b", other)):
                tape = replay.Tape(tapes / f"{name}-explore")
                replay.standing(tape, tape.land(), replays / f"world-{letter}.mcpr")
        (replays / "ready").touch()

    say("filming")
    version = wide.run["minecraft"]
    exe, resources = client(racers["horizon"][1].name, vanilla, version, work)
    todo = [f for f in camera.FILMS if (other or not f.startswith("world-")) and not (shots / f"{f}.mp4").exists()]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda f: camera.film(f, exe, resources, replays, work / "camera", shots), todo))

    say("drawing")
    data = numbers(results, names, tapes, other)
    for shot in sorted(shots.glob("*.mp4")):
        pictures = page / "f" / shot.stem
        if not pictures.exists():
            part = page / "f" / f"{shot.stem}.part"
            shutil.rmtree(part, ignore_errors=True)
            part.mkdir(parents=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", shot, "-vf", f"select='gte(n,{camera.FPS})'", "-fps_mode",
                            "passthrough", "-q:v", "2", part / "%05d.jpg"], check=True)
            part.rename(pictures)
        data["films"][shot.stem] = len(list(pictures.iterdir()))
    (page / "data.json").write_text(json.dumps(data))
    with zipfile.ZipFile(vanilla.dir / version / f"launcher/versions/{version}/{version}.jar") as jar:
        textures = "assets/minecraft/textures/"
        for name in jar.namelist():
            if name.startswith(tuple(textures + part for part in ("block/", "item/", "gui/", "font/ascii"))):
                jar.extract(name, work / "film-parts/jar")
    if not (page / "tex").exists():
        (page / "tex").symlink_to(work / "film-parts/jar" / textures)
    for file in ("video.html", "film.js", "wind.py"):
        shutil.copy(HERE / file, page / file)
    length = subprocess.run(["node", "film.js", "length"], cwd=page, check=True, capture_output=True, text=True).stdout
    subprocess.run([sys.executable, "wind.py", "wind.wav", str(float(length) + .4)], cwd=page, check=True)
    subprocess.run(["node", "film.js", "film", "whole.mp4", "wind.wav"], cwd=page, check=True)
    say("packing")
    shutil.move(page / "whole.mp4", out / "tickrace-1440p.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", out / "tickrace-1440p.mp4", "-vf", "scale=1920:-2:flags=area",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-maxrate", "9M", "-bufsize", "18M", "-c:a",
                    "aac", "-b:a", "160k", "-movflags", "+faststart", out / "tickrace.mp4"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "2.5", "-i", out / "tickrace-1440p.mp4", "-frames:v", "1",
                    "-vf", "scale=1280:-2", "-q:v", "4", out / "tickrace.jpg"], check=True)
    (out / "tickrace.json").write_text(json.dumps({"date": results["date"], "servers": names}) + "\n")
    say("done: " + ", ".join(f"{f.name} {f.stat().st_size / 1e6:.0f} MB" for f in sorted(out.iterdir())))


if __name__ == "__main__":
    main()

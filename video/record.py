"""Short extra races for the film: every packet the first player gets, and CPU and RAM four times a second.

They run after the real race and count for nothing: the numbers on the site and the results in the film come from
the race itself. The recorder is the players' program with one more option, `--tape`.
"""

import json
import threading
import time

from tickrace import race

# (name of the recording, event, changes to it, players walk on the ground)
RACERS = (
    ("explore", "explore", {"warmup": 0, "seconds": 26}, False),
    ("crowd", "crowd", {"warmup": 20, "seconds": 14}, False),
    ("mobs", "mobs", {"warmup": 15, "seconds": 14}, False),
)
# What the camera sees behind the numbers.
SCENES = (
    ("wide", "explore", {"warmup": 0, "seconds": 38}, False),
    ("scene-crowd", "crowd", {"warmup": 12, "seconds": 16}, True),
)


def record(server, installed, vanilla, exe, work, out, event_name, changes, ground):
    """One server, one event; writes tape.bin and run.json into `out`."""
    out.mkdir(parents=True, exist_ok=True)
    event = {**race.EVENTS[event_name], **changes}
    running = race.Running(server, installed, work / "tape", out / "server.log")
    began = time.time()
    samples, stop, bots = [], threading.Event(), None

    def sample():
        last = None
        while not stop.is_set():
            cpu, ram = running.use()
            now = time.time()
            if last:
                samples.append({"t": round(now - began, 3), "cpu": round((cpu - last[1]) / (now - last[0]), 3),
                                "ram": round(ram)})
            last = (now, cpu)
            stop.wait(0.25)

    watcher = threading.Thread(target=sample, daemon=True)
    watcher.start()
    try:
        answer, _ = running.wait()
        protocol = answer["version"]["protocol"]
        minecraft = vanilla.for_protocol(protocol)
        ids, _ = vanilla.reports(minecraft)
        bots = race.Bots(exe, running, protocol, ids, event,
                         extra=["--tape", out / "tape.bin", *(["--ground"] if ground else [])])
        home = bots.line("ready").split()[1:]
        ready = time.time()
        if event.get("mobs"):
            race.herd(running, bots, home, event["mobs"])
        if event_name == "explore":
            time.sleep(8)  # the land around the spawn is there before anyone leaves
        bots.say("go")
        bots.line("measuring")
        go = time.time()
        bots.line("measured")
        seen = json.loads(bots.line("{"))
        if seen["ready"] < seen["bots"] or seen["lost"]:
            raise race.Failed(f"{seen['ready']} of {seen['bots']} players got in, {seen['lost']} were dropped")
    finally:
        stop.set()
        watcher.join()
        if bots:
            bots.close()
        running.close()
    (out / "run.json").write_text(json.dumps({
        "minecraft": minecraft, "protocol": protocol, "ids": str(ids.resolve()), "home": home, "began": began,
        "ready": ready, "go": go, "samples": samples}))


def record_all(ready, vanilla, exe, work, out):
    """`ready` is {name: (server, installed)}; returns the servers whose every recording worked."""
    good = []
    for name, (server, installed) in ready.items():
        jobs = RACERS + (SCENES if name == "horizon" else ())
        fine = True
        for what, event, changes, ground in jobs:
            for attempt in range(2):
                try:
                    folder = out / f"{name}-{what}"
                    record(server, installed, vanilla, exe, work, folder, event, changes, ground)
                    # Only the land and Horizon's scenes are filmed; of the rest the samples are enough.
                    if what in ("crowd", "mobs") and (name, what) != ("horizon", "mobs"):
                        (folder / "tape.bin").unlink()
                    print(f"recorded {name} {what}", flush=True)
                    break
                except Exception as e:  # a server that breaks is left out of the film
                    print(f"recording {name} {what}: {type(e).__name__}: {e}", flush=True)
            else:
                fine = False
                break
        if fine:
            good.append(name)
    return good

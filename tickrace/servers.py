"""The racers. Each one knows its newest build, how to install it, and how to write the race's settings.

To add a server: subclass Server, fill in `latest`, `install` and `prepare`, and put it in ALL. The rules are in
docs/rules.md: the newest public build, its own defaults, and only the settings every other server gets too.
"""

import base64
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import urllib.parse
from pathlib import Path

from .fetch import download, get_json, java

# The settings of the race, the same for everyone.
VIEW = 10
PLAYERS = 200


class Server:
    name = ""  # used on the command line and in the results
    title = ""
    language = ""
    home = ""  # its website
    note = ""  # what a reader should know about this one's results

    def __init__(self, work, vanilla, heap):
        self.dir = Path(work) / "servers" / self.name
        self.vanilla = vanilla
        self.heap = heap

    def latest(self):
        """{'build': what identifies the newest build, 'minecraft': its game version if known, ...}"""
        raise NotImplementedError

    def install(self, build):
        """Puts the build under self.dir and returns what `prepare` needs (a path)."""
        raise NotImplementedError

    def local(self, path):
        """Uses a build made by hand (`--use name=path`)."""
        return Path(path).resolve()

    def prepare(self, installed, run, port, seed):
        """Writes the settings into the empty folder `run`; returns the command and extra environment."""
        raise NotImplementedError


def properties(port, seed):
    return {
        "server-ip": "127.0.0.1", "server-port": port, "online-mode": "false", "level-seed": seed,
        "view-distance": VIEW, "simulation-distance": VIEW, "max-players": PLAYERS, "difficulty": "easy",
        "gamemode": "creative", "force-gamemode": "true", "allow-flight": "true", "spawn-protection": 0,
        "white-list": "false", "enforce-secure-profile": "false", "pause-when-empty-seconds": 0,
    }


class JavaServer(Server):
    language = "Java"

    def jar_command(self, jar):
        return [java(), f"-Xmx{self.heap}", "-jar", str(jar), "nogui"]

    def prepare(self, installed, run, port, seed):
        (run / "eula.txt").write_text("eula=true\n")
        lines = [f"{k}={v}\n" for k, v in properties(port, seed).items()]
        (run / "server.properties").write_text("".join(lines))
        return self.jar_command(installed), {}


class VanillaServer(JavaServer):
    name, title, home = "vanilla", "Vanilla", "https://www.minecraft.net/download/server"
    note = "Mojang's own server: the yardstick."

    def latest(self):
        version = self.vanilla.versions()["latest"]["release"]
        return {"build": version, "minecraft": version}

    def install(self, build):
        return self.vanilla.jar(build["minecraft"]).resolve()


class PaperServer(JavaServer):
    name, title, home = "paper", "Paper", "https://papermc.io"
    note = "Makes new land with few threads unless you change worker-threads: on 3 cores it uses one."

    def latest(self):
        api = f"https://fill.papermc.io/v3/projects/{self.name}"
        for version in (v for group in get_json(api)["versions"].values() for v in group):
            if "-" in version:  # release candidates
                continue
            builds = get_json(f"{api}/versions/{version}/builds")
            if builds:
                b = builds[0]
                file = b["downloads"]["server:default"]
                return {"build": f"{version} #{b['id']}", "minecraft": version, "channel": b["channel"].lower(),
                        "url": file["url"], "sha256": file["checksums"]["sha256"]}
        raise RuntimeError(f"{self.title} has no build")

    def install(self, build):
        return download(build["url"], self.dir / build["sha256"][:12] / "server.jar", sha256=build["sha256"]).resolve()

    def prepare(self, installed, run, port, seed):
        command = super().prepare(installed, run, port, seed)
        # The jar patches Mojang's; keep that work next to it so that it isn't part of the start-up time.
        cache = installed.parent / "patched"
        if not cache.exists():
            subprocess.run([java(), "-Dpaperclip.patchonly=true", "-jar", installed], cwd=run, check=True,
                           capture_output=True)
            fresh = installed.parent / "patched.new"
            fresh.mkdir()
            for part in ("cache", "libraries", "versions"):
                shutil.move(run / part, fresh / part)
            fresh.rename(cache)
        for part in ("cache", "libraries", "versions"):
            (run / part).symlink_to(cache / part)
        # All players come from one address here, which this guard against floods would refuse.
        (run / "bukkit.yml").write_text("settings:\n  connection-throttle: -1\n")
        return command


class FoliaServer(PaperServer):
    name, title, home = "folia", "Folia", "https://papermc.io/software/folia"
    note = ("Splits the world into regions that tick on their own: made for big servers whose players are spread out. "
            "Few threads for new land, like Paper.")


class PurpurServer(PaperServer):
    name, title, home = "purpur", "Purpur", "https://purpurmc.org"
    note = "Made from Paper: few threads for new land, too."

    def latest(self):
        api = "https://api.purpurmc.org/v2/purpur"
        version = get_json(api)["versions"][-1]
        b = get_json(f"{api}/{version}/latest")
        return {"build": f"{version} #{b['build']}", "minecraft": version, "md5": b["md5"],
                "url": f"{api}/{version}/{b['build']}/download"}

    def install(self, build):
        return download(build["url"], self.dir / build["md5"][:12] / "server.jar", md5=build["md5"]).resolve()


class FabricServer(JavaServer):
    name, title, home = "fabric", "Fabric + mods", "https://fabricmc.net"
    note = "With the usual speed mods: Lithium, C2ME and FerriteCore."
    MODS = ("lithium", "c2me-fabric", "ferrite-core")

    def latest(self):
        meta = "https://meta.fabricmc.net/v2/versions"
        version = next(v["version"] for v in get_json(f"{meta}/game") if v["stable"])
        loader = next(v["loader"]["version"] for v in get_json(f"{meta}/loader/{version}") if v["loader"]["stable"])
        installer = next(v["version"] for v in get_json(f"{meta}/installer") if v["stable"])
        mods = []
        for mod in self.MODS:
            query = urllib.parse.urlencode({"loaders": '["fabric"]', "game_versions": json.dumps([version])})
            found = get_json(f"https://api.modrinth.com/v2/project/{mod}/version?{query}")
            if found:
                file = next((f for f in found[0]["files"] if f["primary"]), found[0]["files"][0])
                mods.append({"mod": mod, "version": found[0]["version_number"], "url": file["url"],
                             "sha512": file["hashes"]["sha512"]})
        return {"build": f"{version} loader {loader}, " + ", ".join(f"{m['mod']} {m['version']}" for m in mods),
                "minecraft": version, "mods": mods,
                "url": f"{meta}/loader/{version}/{loader}/{installer}/server/jar"}

    def install(self, build):
        there = self.dir / re.sub(r"[^\w.-]+", "_", build["build"])[:150]
        for m in build["mods"]:
            download(m["url"], there / "mods" / f"{m['mod']}.jar", sha512=m["sha512"])
        return download(build["url"], there / "server.jar").resolve()

    def prepare(self, installed, run, port, seed):
        command = super().prepare(installed, run, port, seed)
        cache = installed.parent / "loader"
        if not cache.exists():
            cache.mkdir()
            (cache / "versions").mkdir()
            (cache / "libraries").mkdir()
        (run / "mods").symlink_to(installed.parent / "mods")
        (run / ".fabric").symlink_to(cache)
        (run / "libraries").symlink_to(cache / "libraries")
        (run / "versions").symlink_to(cache / "versions")
        return command


class HorizonServer(Server):
    name, title, language, home = "horizon", "Horizon", "Rust", "https://playhorizon.dev"
    note = "The newest nightly. The author of this benchmark contributes to Horizon."

    def latest(self):
        base = "https://dl.playhorizon.dev"
        listed = json.loads(base64.b64decode(get_json(f"{base}/dist/releases.json")["payload"]))
        file = "horizon-server-linux-x86_64.tar.gz"
        found = [(t["tag"], f) for t in listed["tags"] for f in t["files"]
                 if f["name"] == file and re.fullmatch(r"nightly-[\d-]+-[0-9a-f]+", t["tag"])]
        tag, f = max(found, key=lambda x: x[0][:18])
        return {"build": tag, "url": f"{base}/{tag}/{file}", "sha256": f["sha256"]}

    def install(self, build):
        there = self.dir / build["build"]
        if not there.exists():
            archive = download(build["url"], self.dir / f"{build['build']}.tar.gz", sha256=build["sha256"])
            fresh = self.dir / "new"
            shutil.rmtree(fresh, ignore_errors=True)
            with tarfile.open(archive) as t:
                t.extractall(fresh, filter="data")
            next(fresh.iterdir()).rename(there)
        return self.local(there)

    def local(self, path):
        """Horizon ships nothing of Mojang's: its own tool makes what it needs from the game's files, once."""
        path = Path(path).resolve()
        version = json.loads((path / "research-lock.json").read_text())["minecraft"]["version"]
        resources = path / "prepared"
        if not (resources / ".done").exists():
            files = self.vanilla.client_files(version, self.vanilla.dir / version / "launcher").resolve()
            env = dict(os.environ, HORIZON_HOME=str(path / "home"), JAVA_HOME=str(Path(java()).resolve().parents[1]))
            subprocess.run([path / "horizon-prepare", "--prepare", "--minecraft-dir", files,
                            "--server-jar", self.vanilla.jar(version).resolve(), "--output", resources],
                           cwd=path, env=env, check=True, capture_output=True)
            (resources / ".done").touch()
        return path

    def prepare(self, installed, run, port, seed):
        exe = str(installed / "horizon-server")
        env = {"HORIZON_HOME": str(run / "home"), "HORIZON_NO_AUDIO": "1", "XDG_DATA_HOME": str(run / "home"),
               "XDG_CONFIG_HOME": str(run / "home")}
        subprocess.run([exe, "--dir", run, "init", "--eula", "--world", "world", "--seed", seed, "--port", str(port),
                        "--no-whitelist", "--offline", "--yes"], env={**os.environ, **env}, check=True,
                       capture_output=True)
        there = run / "server.toml"
        text = there.read_text()
        for key, value in {"bind": '"127.0.0.1"', "max_players": PLAYERS, "view_distance": VIEW,
                           "simulation_distance": VIEW, "game_mode": '"creative"', "difficulty": '"easy"',
                           "resources": json.dumps(str(installed / "prepared"))}.items():
            text, n = re.subn(rf"(?m)^{key} = [^#\n]*", f"{key} = {value} ", text, count=1)
            if not n:
                raise RuntimeError(f"server.toml has no {key}")
        extra = {k: v for k, v in properties(port, seed).items()
                 if k in ("force-gamemode", "allow-flight", "spawn-protection", "enforce-secure-profile",
                          "pause-when-empty-seconds")}
        text = text.replace("[properties]", "[properties]\n" + "\n".join(f'{k} = {v}' for k, v in extra.items()), 1)
        there.write_text(text)
        return [exe, "--dir", str(run), "run"], env


def github_release(repository, which, wanted):
    release = get_json(f"https://api.github.com/repos/{repository}/releases/{which}")
    asset = next((a for a in release["assets"] if re.search(wanted, a["name"])), None)
    if not asset:
        raise RuntimeError(f"{repository} {release['tag_name']} has no file like {wanted}")
    digest = (asset.get("digest") or "").removeprefix("sha256:")
    return release, {"url": asset["browser_download_url"], "file": asset["name"], "sha256": digest or None,
                     "updated": asset["updated_at"]}


def executable(path):
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path.resolve()


def set_toml(text, section, key, value):
    """Sets one key of a TOML file, keeping the rest as the server wrote it. section '' is the top."""
    head = re.search(rf"(?m)^\[{re.escape(section)}\][^\n]*\n", text) if section else None
    if section and not head:
        return text.rstrip("\n") + f"\n\n[{section}]\n{key} = {value}\n"
    start = head.end() if head else 0
    stop = re.compile(r"(?m)^\[").search(text, start)
    end = stop.start() if stop else len(text)
    body, n = re.subn(rf"(?m)^{re.escape(key)}\s*=[^\n]*", lambda _: f"{key} = {value}", text[start:end], count=1)
    if not n:
        body = f"{key} = {value}\n" + body
    return text[:start] + body + text[end:]


class PumpkinServer(Server):
    name, title, language, home = "pumpkin", "Pumpkin", "Rust", "https://pumpkinmc.org"
    note = "Still being written: parts of the game are missing, and what is missing costs no time."

    def latest(self):
        _, file = github_release("Pumpkin-MC/Pumpkin", "tags/nightly", r"^pumpkin-X64-v3-Linux$")
        # The nightly is one release whose files are replaced: its own date and branch stay the same for months.
        # So the build is named by when its file came, to the minute: there can be two in a day.
        return {"build": f"nightly {file['updated'][:16].replace('T', ' ')}", **file}

    def install(self, build):
        name = re.sub(r"\W+", "_", build["build"])
        return executable(download(build["url"], self.dir / name / "pumpkin", sha256=build["sha256"]))

    def prepare(self, installed, run, port, seed):
        text = ""
        for section, key, value in (
            ("", "seed", f'"{seed}"'), ("", "default_difficulty", '"Easy"'), ("", "default_gamemode", '"Creative"'),
            ("", "force_gamemode", "true"), ("", "spawn_protection", "0"), ("", "white_list", "false"),
            ("", "use_tty", "false"),
            ("networking.java", "address", f'"127.0.0.1:{port}"'), ("networking.java", "online_mode", "false"),
            ("networking.java", "encryption", "false"), ("networking.java", "max_players", PLAYERS),
            ("networking.java", "view_distance", VIEW), ("networking.java", "simulation_distance", VIEW),
            ("networking.bedrock", "enabled", "false"), ("networking.lan_broadcast", "enabled", "false"),
            ("telemetry", "enabled", "false"),
        ):
            text = set_toml(text, section, key, value)
        (run / "pumpkin.toml").write_text(text)
        return [str(installed)], {}


class SteelServer(Server):
    name, title, language, home = "steelmc", "SteelMC", "Rust", "https://steelmc.dev"
    note = "Still being written: parts of the game are missing, and what is missing costs no time."

    def latest(self):
        release, file = github_release("Steel-Foundation/SteelMC", "latest", r"^steel-linux$")
        return {"build": release["tag_name"], **file}

    def install(self, build):
        name = re.sub(r"[^\w.]+", "_", build["build"])
        return executable(download(build["url"], self.dir / name / "steel", sha256=build["sha256"]))

    def prepare(self, installed, run, port, seed):
        # Its first start writes the default files; they are kept, and only the race's settings change.
        defaults = self.dir / ("defaults-" + str(installed.stat().st_mtime_ns))
        if not defaults.exists():
            first_start(installed, defaults)
        shutil.copytree(defaults, run / "config", dirs_exist_ok=True)
        text = (run / "config/config.toml").read_text()
        for key, value in {"server_port": port, "max_players": PLAYERS, "view_distance": VIEW,
                           "simulation_distance": VIEW, "online_mode": "false", "encryption": "false",
                           "allow_flight": "true"}.items():
            text = set_toml(text, "server", key, value)
        (run / "config/config.toml").write_text(text)
        text = (run / "config/worlds.toml").read_text()
        for key, value in {"seed": f'"{seed}"', "default_gamemode": '"creative"', "difficulty": '"easy"'}.items():
            text = set_toml(text, "", key, value)
        (run / "config/worlds.toml").write_text(text)
        return [str(installed)], {}


def first_start(exe, keep):
    """Starts a server once in an empty folder until it has written its config folder, and keeps that."""
    import tempfile
    import time
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.Popen([exe], cwd=d, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(300):
                if (Path(d) / "config/worlds.toml").exists():
                    time.sleep(1)
                    break
                time.sleep(0.1)
        finally:
            p.kill()
            p.wait()
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(Path(d) / "config", keep)


ALL = {s.name: s for s in (HorizonServer, PaperServer, PurpurServer, FoliaServer, FabricServer, PumpkinServer,
                           SteelServer, VanillaServer)}

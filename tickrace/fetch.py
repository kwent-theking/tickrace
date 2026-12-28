"""Downloads, and what the official server jar says about its version of the protocol.

Everything of Mojang's is fetched from Mojang by the person who runs the race, into the work folder. Nothing of it
is part of this repository, and it must never be added.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AGENT = "tickrace (Minecraft server benchmark)"
MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


def request(url):
    headers = {"User-Agent": AGENT}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)


def get_json(url):
    for attempt in range(3):
        try:
            with request(url) as r:
                return json.load(r)
        except OSError as e:
            if attempt == 2 or getattr(e, "code", 500) < 500:  # a 404 stays a 404
                raise
            time.sleep(5)


def download(url, path, **digest):
    """Fetches url to path unless it is there already; digest is sha1=, sha256= or sha512= and is checked."""
    path = Path(path)
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    (kind, expected), = digest.items() or [("sha256", None)]
    for attempt in range(3):
        h = hashlib.new(kind)
        try:
            with request(url) as r, open(part, "wb") as f:
                while block := r.read(1 << 20):
                    h.update(block)
                    f.write(block)
            break
        except OSError:
            if attempt == 2:
                raise
    if expected and h.hexdigest() != expected:
        part.unlink()
        raise RuntimeError(f"{url}: the download does not match its checksum")
    part.rename(path)
    return path


def java():
    """A Java 25 (or newer): $JAVA_HOME's, the PATH's, or one in the usual Linux folder."""
    found = [Path(os.environ["JAVA_HOME"]) / "bin/java"] if os.environ.get("JAVA_HOME") else []
    if shutil.which("java"):
        found.append(Path(shutil.which("java")))
    found += sorted(Path("/usr/lib/jvm").glob("*/bin/java")) if Path("/usr/lib/jvm").exists() else []
    for exe in found:
        if exe.exists():
            out = subprocess.run([exe, "-version"], capture_output=True, text=True).stderr
            m = re.search(r'version "(\d+)', out)
            if m and int(m[1]) >= 25:
                return str(exe)
    raise RuntimeError("Java 25 or newer is needed. Install it, or point JAVA_HOME at it.")


class Vanilla:
    """The official server jars, and what their own data generator reports."""

    def __init__(self, work):
        self.dir = Path(work) / "minecraft"
        self.manifest = None

    def versions(self):
        self.manifest = self.manifest or get_json(MANIFEST)
        return self.manifest

    def details(self, version):
        entry = next(v for v in self.versions()["versions"] if v["id"] == version)
        path = download(entry["url"], self.dir / version / "version.json", sha1=entry["sha1"])
        return json.loads(path.read_text())

    def jar(self, version):
        server = self.details(version)["downloads"]["server"]
        return download(server["url"], self.dir / version / "server.jar", sha1=server["sha1"])

    def protocol(self, version):
        with zipfile.ZipFile(self.jar(version)) as z:
            return json.loads(z.read("version.json"))["protocol_version"]

    def for_protocol(self, protocol):
        """The newest release that speaks this protocol number."""
        releases = [v["id"] for v in self.versions()["versions"] if v["type"] == "release"]
        for version in releases[:15]:
            if self.protocol(version) == protocol:
                return version
        raise RuntimeError(f"no recent Minecraft release speaks protocol {protocol}")

    def reports(self, version):
        """Writes the packet ids where the bots read them; returns that file and the block states that are air."""
        out = self.dir / version / "reports"
        ids = out / "packets.txt"
        if not ids.exists():
            made = self.dir / version / "generated"
            subprocess.run(
                [java(), "-DbundlerMainClass=net.minecraft.data.Main", "-jar", self.jar(version).resolve(),
                 "--reports", "--output", made.resolve()],
                cwd=self.dir / version, check=True, capture_output=True)
            packets = json.loads((made / "reports/packets.json").read_text())
            blocks = json.loads((made / "reports/blocks.json").read_text())
            out.mkdir(exist_ok=True)
            air = [s["id"] for b in ("air", "cave_air", "void_air") for s in blocks["minecraft:" + b]["states"]]
            (out / "air.txt").write_text(",".join(map(str, air)))
            ids.write_text("".join(
                f"{phase}/{way}/{name.split(':')[1]} {packet['protocol_id']}\n"
                for phase, ways in packets.items() for way, all_ in ways.items() for name, packet in all_.items()))
            shutil.rmtree(made)
        return ids, (out / "air.txt").read_text()

    def client_files(self, version, into):
        """The client jar and libraries, laid out as the official launcher does (Horizon reads block shapes and
        the like from them). No sounds or textures beyond the jar's own."""
        d = self.details(version)
        into = Path(into)
        jobs = [(d["downloads"]["client"], into / f"versions/{version}/{version}.jar"),
                (d["assetIndex"], into / f"assets/indexes/{d['assetIndex']['id']}.json")]
        for lib in d["libraries"]:
            rules = lib.get("rules")
            allowed = not rules
            for rule in rules or []:
                if "os" not in rule or rule["os"].get("name") == "linux":
                    allowed = rule["action"] == "allow"
            artifact = lib.get("downloads", {}).get("artifact")
            if allowed and artifact:
                jobs.append((artifact, into / "libraries" / artifact["path"]))
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda j: download(j[0]["url"], j[1], sha1=j[0]["sha1"]), jobs))
        copy = into / f"versions/{version}/{version}.json"
        copy.write_text((self.dir / version / "version.json").read_text())
        return into

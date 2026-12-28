"""Turns recordings into replays (.mcpr) that Horizon's client opens."""

import json
import struct
import zipfile


def varint(data, at=0):
    value = shift = 0
    while True:
        b = data[at]
        at += 1
        value |= (b & 127) << shift
        shift += 7
        if b < 128:
            return value, at


def put(n):
    out = b""
    while n > 127:
        out += bytes([n & 127 | 128])
        n >>= 7
    return out + bytes([n])


class Tape:
    """One recording: run.json, and the packets in tape.bin."""

    def __init__(self, folder):
        self.folder = folder
        self.run = json.loads((folder / "run.json").read_text())
        self.play, self.config = {}, {}
        for line in open(self.run["ids"]):
            name, number = line.rsplit(" ", 1)
            phase, way, name = name.split("/", 2)
            if way == "clientbound" and phase in ("play", "configuration"):
                (self.play if phase == "play" else self.config)[name] = int(number)

    def packets(self):
        """(kind, time, packet number, packet, where its body starts). Kinds: 0 before the game, 1 the first
        player's, 2 a chunk that another player saw first."""
        with open(self.folder / "tape.bin", "rb") as f:
            while len(head := f.read(13)) == 13:
                time, size = struct.unpack("<dI", head[1:])
                packet = f.read(size)
                if len(packet) < size:
                    break
                number, at = varint(packet)
                yield head[0], time, number, packet, at

    def land(self):
        """{position: packet} of every chunk that any player got"""
        chunk, out = self.play["level_chunk_with_light"], {}
        for kind, _, number, packet, at in self.packets():
            if kind and number == chunk:
                out.setdefault(packet[at:at + 8], packet)
        return out

    def arrivals(self):
        """[(position, seconds after the start of the event)], in the order of their arrival"""
        chunk, out = self.play["level_chunk_with_light"], {}
        for kind, time, number, packet, at in self.packets():
            if kind and number == chunk:
                out.setdefault(struct.unpack(">ii", packet[at:at + 8]), time - self.run["go"])
        return sorted(out.items(), key=lambda x: x[1])


def write(tape, file, packets, start_ms, land):
    """`packets` is [(milliseconds, packet)]; the film starts at start_ms."""
    # Not the tags: the client has its own, and refuses a replay whose tags name what its registries leave out.
    before = [(0, p) for kind, _, number, p, _ in tape.packets()
              if kind == 0 and number in (tape.config["registry_data"], tape.config["update_enabled_features"])]
    file.parent.mkdir(parents=True, exist_ok=True)
    pack = lambda rows: b"".join(struct.pack(">II", t, len(p)) + p for t, p in rows)
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.writestr("metaData.json", json.dumps({
            "singleplayer": False, "serverName": "race", "duration": packets[-1][0], "date": 0,
            "mcversion": tape.run["minecraft"], "fileFormat": "MCPR", "fileFormatVersion": 14,
            "protocol": tape.run["protocol"], "generator": "tickrace", "selfId": 1, "players": []}))
        z.writestr("configuration.tmcpr", pack(before))
        z.writestr("recording.tmcpr", pack(packets))
    file.with_suffix(".json").write_text(json.dumps({"start_ms": start_ms, "radius": radius(tape, land)}))


def radius(tape, land):
    """How many chunks the land reaches around the spawn, in every direction."""
    have = {struct.unpack(">ii", position) for position in land}
    x, z = (int(float(tape.run["home"][i]) // 16) for i in (0, 2))
    r = 0
    while all((x + a, z + b) in have for a in range(-r, r + 1) for b in range(-r, r + 1) if a * a + b * b <= r * r):
        r += 1
    return r - 1


def standing(tape, land, file):
    """Only the land, with nobody in it."""
    ids = tape.play
    centre, radius = ids["set_chunk_cache_center"], ids["set_chunk_cache_radius"]
    names = ("rotate_head", "set_equipment", "update_attributes", "bundle_delimiter", "player_info_update",
             "forget_level_chunk", "set_chunk_cache_center", "set_chunk_cache_radius", "light_update", "system_chat",
             "level_event", "sound", "level_particles", "level_chunk_with_light")
    drop = {n for name, n in ids.items() if "entity" in name or "entities" in name or name in names}
    out, placed = [], False
    for kind, time, number, packet, _ in tape.packets():
        if kind != 1:
            continue
        if time > tape.run["ready"]:
            break
        if number == centre and not placed:
            placed = True
            out += [(0, packet), (0, put(radius) + put(64)), *((300, p) for p in land.values())]
        elif number not in drop:
            out.append((300 if placed else 0, packet))
    out.append((40000, out[-1][1]))
    write(tape, file, out, 2000, land)


def scene(tape, land, file):
    """The recording as it was, with more of the same world around what the player saw."""
    ids = tape.play
    centre, radius = ids["set_chunk_cache_center"], ids["set_chunk_cache_radius"]
    drop = {ids["forget_level_chunk"], centre, radius}
    mine = [(t, n, p, at) for kind, t, n, p, at in tape.packets() if kind == 1]
    have = {p[at:at + 8] for _, n, p, at in mine if n == ids["level_chunk_with_light"]}
    began, home = mine[0][0], [int(float(tape.run["home"][i]) // 16) for i in (0, 2)]
    out, placed = [], False
    for time, number, packet, _ in mine:
        ms = round((time - began) * 1000)
        if number == centre and not placed:
            placed = True
            out += [(ms, packet), (ms, put(radius) + put(48))]
            for position, p in land.items():
                x, z = struct.unpack(">ii", position)
                if position not in have and max(abs(x - home[0]), abs(z - home[1])) <= 30:
                    out.append((ms, p))
        if number not in drop:
            out.append((ms, packet))
    write(tape, file, out, round((tape.run["go"] - began) * 1000), land)

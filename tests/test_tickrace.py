"""python3 -m unittest discover tests"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tickrace import cli, race, servers
from tickrace.servers import set_toml


class Settings(unittest.TestCase):
    def test_a_key_is_replaced_in_its_own_section_only(self):
        text = 'port = 1\n\n[a]\nport = 2 # old\nname = "x"\n\n[b]\nport = 3\n'
        self.assertEqual(set_toml(text, "a", "port", 9), 'port = 1\n\n[a]\nport = 9\nname = "x"\n\n[b]\nport = 3\n')
        self.assertEqual(set_toml(text, "", "port", 9)[:9], "port = 9\n")

    def test_missing_keys_and_sections_are_added(self):
        self.assertEqual(set_toml("[a]\nx = 1\n", "a", "y", 2), "[a]\ny = 2\nx = 1\n")
        self.assertEqual(set_toml("x = 1\n", "a.b", "y", 2), "x = 1\n\n[a.b]\ny = 2\n")


class Builds(unittest.TestCase):
    def test_a_replaced_pumpkin_nightly_counts_as_a_new_build(self):
        def build(commit, day):
            release = {"tag_name": "nightly", "target_commitish": "master", "published_at": "2026-03-25T00:00:00Z",
                       "assets": [{"name": "pumpkin-X64-v3-Linux", "browser_download_url": "u", "digest": "sha256:1",
                                   "updated_at": day + "T01:00:00Z"}]}
            answers = {"releases/tags/nightly": release, "commits/nightly": {"sha": commit}}
            with mock.patch.object(servers, "get_json", lambda url: answers[url.split("/Pumpkin/")[1]]):
                return servers.PumpkinServer("work", None, "4G").latest()["build"]
        self.assertEqual(build("7e06dabc26ee", "2026-12-26"), "nightly 7e06dab 2026-12-26")
        self.assertNotEqual(build("7e06dabc26ee", "2026-12-26"), build("3b66305cba10", "2026-12-27"))


class Results(unittest.TestCase):
    def test_the_middle_round_counts_and_failed_rounds_do_not(self):
        runs = [{"ram_mb": 30}, {"failed": "crashed"}, {"ram_mb": 10}, {"ram_mb": 11}]
        self.assertEqual(cli.middle(runs), {"ram_mb": {"median": 11, "min": 10, "max": 30}})
        self.assertIsNone(cli.middle([{"failed": "crashed"}]))

    def test_the_history_gets_one_line_a_race(self):
        report = {"date": "2026-01-01", "machine": {"cpu": "c"}, "servers": {
            "a": {"build": "1", "results": {"start": {"playable_s": {"median": 2.5}}, "mobs": None}},
            "b": {"failed": "could not be fetched"}}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "history.json"
            cli.remember(report, path)
            cli.remember(report, path)
            lines = json.loads(path.read_text())
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["servers"], {"a": {"build": "1", "start.playable_s": 2.5}, "b": {"build": None}})


class Wire(unittest.TestCase):
    def test_varints_match_the_protocol_documentation(self):
        self.assertEqual(race.varint(300), b"\xac\x02")
        self.assertEqual(race.varint(25565), b"\xdd\xc7\x01")


if __name__ == "__main__":
    unittest.main()

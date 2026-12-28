"""python3 -m unittest discover tests"""

import argparse
import contextlib
import datetime
import io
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
        def latest(uploaded):
            release = {"tag_name": "nightly", "target_commitish": "master", "published_at": "2026-03-25T00:00:00Z",
                       "assets": [{"name": "pumpkin-X64-v3-Linux", "browser_download_url": "u", "digest": "sha256:1",
                                   "updated_at": uploaded}]}
            with mock.patch.object(servers, "get_json", return_value=release):
                return servers.PumpkinServer("work", None, "4G").latest()["build"]
        self.assertEqual(latest("2026-12-27T04:10:36Z"), "nightly 2026-12-27 04:10")
        self.assertNotEqual(latest("2026-12-27T04:10:36Z"), latest("2026-12-27T15:30:00Z"))

    def test_only_a_new_build_starts_a_race(self):
        def code(now):
            with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "newest", return_value={"a": now}), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                last = Path(d) / "latest.json"
                last.write_text(json.dumps({"servers": {"a": {"build": "1"}}}))
                with self.assertRaises(SystemExit) as end:
                    cli.check(argparse.Namespace(last=str(last), work=d))
            return end.exception.code
        self.assertEqual(code({"build": "2"}), 0)
        self.assertEqual(code({"build": "1"}), 3)
        self.assertEqual(code({"error": "HTTPError"}), 3)


class Daily(unittest.TestCase):
    def test_a_race_is_due_when_the_last_one_is_old_enough(self):
        def code(hours_ago):
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
                last = Path(d) / "latest.json"
                began = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=hours_ago)
                last.write_text(json.dumps({"date": began.isoformat(timespec="seconds")}))
                with self.assertRaises(SystemExit) as end:
                    cli.due(argparse.Namespace(last=str(last), hours=16))
            return end.exception.code
        self.assertEqual(code(24), 0)
        self.assertEqual(code(10), 3)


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

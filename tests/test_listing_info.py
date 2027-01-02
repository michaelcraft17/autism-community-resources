"""Tests for data/listing_info.json: the file itself, the refresh's date stamp, and that a re-split keeps it.

  python3 -m unittest tests.test_listing_info
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
import build_listing_info as info  # noqa: E402
import refresh_source  # noqa: E402


class ListingInfo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.path = os.path.join(self.dir, "data", "listing_info.json")
        os.makedirs(os.path.dirname(self.path))

    def test_the_published_file_is_valid(self):
        data = info.load()
        self.assertEqual(info.problems(data), [])
        with open(info.REGISTRY, encoding="utf-8") as f:
            known = {g["prefix"] for s in json.load(f)["sources"] for g in s["groups"]}
        self.assertLessEqual(set(data["refreshed"]), known)

    def test_bad_entries_are_reported(self):
        bad = {"refreshed": {"x": "2099-01-01"}, "added": {"s": ["2026-02-02", "2026-01-01"]},
               "scopes": {"Nobody|Nowhere": {"label": "a", "detail": "b", "url": "http://x", "checked": "soon"}}}
        self.assertEqual(len(info.problems(bad)), 5)

    def test_stamp_changes_only_its_prefixes_and_never_goes_back(self):
        info.save({"refreshed": {"a": "2026-01-01", "b": "2026-01-01"}, "added": {}, "scopes": {}}, self.path)
        info.stamp({"a", "c"}, "2026-03-01", self.path)
        info.stamp({"a"}, "2026-02-01", self.path)
        self.assertEqual(info.load(self.path)["refreshed"], {"a": "2026-03-01", "b": "2026-01-01", "c": "2026-03-01"})

    def run_apply(self, fail=False):
        """refresh_source's copy step, on a throwaway data folder with one changed shard."""
        data, sdata = os.path.join(self.dir, "data"), os.path.join(self.dir, "sdata")
        for d, text in ((data, "old"), (sdata, "new")):
            os.makedirs(os.path.join(d, "us"), exist_ok=True)
            for f in ("us/CA.json", "manifest.json"):
                with open(os.path.join(d, f), "w") as fh:
                    fh.write(text)
        info.save({"refreshed": {"p": "2026-01-01", "q": "2026-01-01"}, "added": {}, "scopes": {}}, self.path)
        me = types.SimpleNamespace(shard_changes=({"us/CA.json"}, set(), set(), True), result=[], warnings=[], o={}, sdata=sdata,
                                   args=types.SimpleNamespace(dry_run=False), src={"groups": [{"prefix": "p"}]})
        stamp = mock.Mock(side_effect=OSError("disk full")) if fail else info.stamp
        with mock.patch.multiple(refresh_source, DATA=data, SCRATCH=os.path.join(self.dir, "scratch"), plan_count_copy=lambda *a: ({}, None)), \
             mock.patch.object(info, "PATH", self.path), mock.patch.object(info, "stamp", stamp), \
             mock.patch.dict(os.environ, REFRESH_TODAY="2026-05-05"), contextlib.redirect_stdout(io.StringIO()):
            cls = next(c for c in vars(refresh_source).values() if isinstance(c, type) and hasattr(c, "apply"))
            cls.apply(me)

    def test_refresh_stamps_its_source(self):
        self.run_apply()
        self.assertEqual(info.load(self.path)["refreshed"], {"p": "2026-05-05", "q": "2026-01-01"})

    def test_a_failed_refresh_restores_everything(self):
        with self.assertRaises(refresh_source.Fail):
            self.run_apply(fail=True)
        self.assertEqual(info.load(self.path)["refreshed"], {"p": "2026-01-01", "q": "2026-01-01"})
        with open(os.path.join(self.dir, "data", "us", "CA.json")) as f:
            self.assertEqual(f.read(), "old")

    def test_a_new_split_keeps_the_file(self):
        with open(os.path.join(REPO, "data", "us", "national.json"), encoding="utf-8") as f:
            rows = json.load(f)[:5]
        with open(os.path.join(self.dir, "community_resources.json"), "w", encoding="utf-8") as f:
            json.dump(rows, f)
        with open(self.path, "w") as f:
            f.write('{"kept": true}')
        with open(os.path.join(self.dir, "data", "stale.json"), "w") as f:
            f.write("[]")
        r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "split_by_region.py")], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        with open(self.path) as f:
            self.assertEqual(f.read(), '{"kept": true}')
        self.assertFalse(os.path.exists(os.path.join(self.dir, "data", "stale.json")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "data", "manifest.json")))


if __name__ == "__main__":
    unittest.main()

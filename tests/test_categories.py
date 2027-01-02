"""The eight categories: the data holds only known keys, and a registry refresh or an imported suggestion keeps them."""
import json
import os
import re
import sys
import unittest
from types import SimpleNamespace

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
import import_github_issues as issues  # noqa: E402
import refresh_source as refresh  # noqa: E402


def site_labels():
    with open(os.path.join(REPO, "index.html"), encoding="utf-8") as f:
        block = f.read().split("const TYPE_META = {", 1)[1].split("};", 1)[0]
    return dict(re.findall(r"(\w+):\s*\{ label:'([^']+)'", block))


class Categories(unittest.TestCase):
    def test_every_us_and_european_row_has_known_categories(self):
        known = set(site_labels())
        self.assertEqual(len(known), 9)
        with open(os.path.join(REPO, "data", "manifest.json"), encoding="utf-8") as f:
            files = [i["file"] for i in json.load(f)["files"] if i["region"] in ("us", "europe")]
        for name in files:
            with open(os.path.join(REPO, "data", name), encoding="utf-8") as f:
                for r in json.load(f):
                    cats = r.get("cats", [])   # a row that a refresh just added has none yet
                    self.assertTrue(set(cats) <= known and len(cats) == len(set(cats)), (name, r["name"], cats))

    def test_a_refreshed_row_keeps_its_categories(self):
        job = SimpleNamespace(old_by_id={"a": {"cats": ["home", "jobs"]}, "b": {}})
        fresh = {"a": {"name": "A"}, "b": {"name": "B"}}
        refresh.Refresh.keep_cats(job, {"a", "b"}, fresh)
        self.assertEqual(fresh, {"a": {"name": "A", "cats": ["home", "jobs"]}, "b": {"name": "B"}})

    def test_the_importer_knows_every_label_on_the_form(self):
        for key, label in site_labels().items():
            row, missing = issues.to_resource({"name": "N", "country": "US", "description": "D", "type": label}, 1)
            self.assertEqual((row["cats"], missing), ([key], []))


if __name__ == "__main__":
    unittest.main()

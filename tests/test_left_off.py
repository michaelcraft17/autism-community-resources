"""Listings taken off the site by choice stay off: none is in the data, and a merge (which every registry refresh
runs) skips one without touching an unrelated group of the same name."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
import left_off  # noqa: E402

KEYS = {left_off.key("Étoile (A.B.)", "75010"), left_off.key("LIGHT TRUST", "CB24 9YX")}


def row(name, address, **kw):
    return dict({"name": name, "address": address, "type": "therapy", "source": "Test register", "services": [], "description": ""}, **kw)


class LeftOff(unittest.TestCase):
    def test_none_is_on_the_site(self):
        keys = left_off.load()
        self.assertTrue(keys)
        with open(os.path.join(REPO, "data", "manifest.json"), encoding="utf-8") as f:
            files = [i["file"] for i in json.load(f)["files"]]
        for name in files:
            with open(os.path.join(REPO, "data", name), encoding="utf-8") as f:
                self.assertEqual([r["name"] for r in json.load(f) if left_off.is_left_off(r, keys)], [], name)

    def test_another_spelling_of_the_same_listing_matches(self):
        for name, address in (("ETOILE  (A B)", "3 rue X, 75010 PARIS, France"), ("Étoile (A.B.)", "Paris 75010"),
                              ("Light Trust", "Unit 8, Impington, Cambridge, cb249yx")):
            self.assertTrue(left_off.is_left_off(row(name, address), KEYS), (name, address))

    def test_a_namesake_elsewhere_does_not(self):
        for name, address in (("Étoile (A.B.)", "3 rue X, 75011 Paris, France"), ("Étoile", "3 rue X, 75010 Paris, France"),
                              ("Étoile (A.B.)", ""), ("Light Trust", "75010 Paris, France"), (None, None)):
            self.assertFalse(left_off.is_left_off(row(name, address), KEYS), (name, address))

    def test_a_merge_skips_it_and_keeps_the_namesake(self):
        """Runs the real merge script on a small copy, the way refresh_source.py does."""
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "tools"))
            for f in ("merge_new_resources.py", "left_off.py"):
                with open(os.path.join(REPO, "tools", f), encoding="utf-8") as src, open(os.path.join(tmp, "tools", f), "w", encoding="utf-8") as dst:
                    dst.write(src.read())
            fresh = [row("Étoile (A.B.)", "9 quai Y, 75010 Paris, France", external_id="t:1"),
                     row("Étoile (A.B.)", "1 rue Z, 69001 Lyon, France", external_id="t:2")]
            for path, rows in (("tools/left_off.json", sorted(KEYS)), ("community_resources.json", []), ("fresh.json", fresh)):
                with open(os.path.join(tmp, path), "w", encoding="utf-8") as f:
                    json.dump(rows, f)
            out = subprocess.run([sys.executable, os.path.join(tmp, "tools", "merge_new_resources.py"), "fresh.json"],
                                 cwd=tmp, capture_output=True, text=True, check=True).stdout
            self.assertIn("'left off': 1", out)
            with open(os.path.join(tmp, "community_resources.json"), encoding="utf-8") as f:
                self.assertEqual([r["external_id"] for r in json.load(f)], ["t:2"])


if __name__ == "__main__":
    unittest.main()

import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import acnc_fetch
import refresh_source as refresh
import registry_common as rc
import stil_fetch


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = os.path.join(tmp, "main.csv")
        self.enterContext(patch.object(acnc_fetch, "SCRATCH", tmp))
        self.enterContext(patch.object(stil_fetch, "SCRATCH", tmp))
        self.enterContext(patch.object(rc, "STATUS", {"refused": []}))
        self.enterContext(patch.object(rc.time, "sleep"))

    def test_503_requires_exhausted_retries_and_opt_in(self):
        error = urllib.error.HTTPError(acnc_fetch.MAIN_URL, 503, "Unavailable", {}, None)
        self.addCleanup(error.close)
        with patch.object(rc.urllib.request, "urlopen", side_effect=error) as request:
            with self.assertRaises(urllib.error.HTTPError):
                rc.download(acnc_fetch.MAIN_URL, self.path)
            self.assertNotIn("unavailable", rc.STATUS)
            request.reset_mock()
            with self.assertRaisesRegex(SystemExit, "HTTP 503"):
                acnc_fetch.need(self.path, acnc_fetch.MAIN_URL)
            self.assertEqual(request.call_count, 3)
        self.assertIn("data.gov.au", rc.STATUS["unavailable"])
        self.assertFalse(os.path.exists(self.path))

    def test_refusal_is_not_an_outage(self):
        error = urllib.error.HTTPError(acnc_fetch.AIS_URL, 403, "Forbidden", {}, None)
        self.addCleanup(error.close)
        with patch.object(rc.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(urllib.error.HTTPError):
                acnc_fetch.need(self.path, acnc_fetch.AIS_URL)
        self.assertEqual(rc.STATUS["refused"][0]["code"], 403)
        self.assertNotIn("unavailable", rc.STATUS)

    def test_closure_html_is_never_cached_or_parsed(self):
        with patch.object(rc, "get", return_value=b"  <html>Systemet er pt. lukket</html>"):
            with self.assertRaisesRegex(SystemExit, "maintenance page"):
                stil_fetch.main()
        self.assertFalse(Path(stil_fetch.SCRATCH, "institutions.json").exists())
        with patch.object(rc, "get", return_value=b"<!DOCTYPE html><h1>The Data.gov.au website is currently down</h1>"):
            with self.assertRaisesRegex(SystemExit, "maintenance page"):
                acnc_fetch.need(self.path, acnc_fetch.AIS_URL)
        self.assertFalse(os.path.exists(self.path))

    def test_recovered_download_is_cached(self):
        data = b"ABN,Charity_Legal_Name\n123,Example\n"
        with patch.object(rc, "get", return_value=data):
            acnc_fetch.need(self.path, acnc_fetch.MAIN_URL)
        self.assertEqual(Path(self.path).read_bytes(), data)
        self.assertNotIn("unavailable", rc.STATUS)


class RotationTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        for key in ("STATE", "OUTCOME", "SUMMARY_LOG", "COMMIT_MSG"):
            self.enterContext(patch.object(refresh, key, os.path.join(tmp, key)))
        self.output = Path(tmp, "output")
        self.enterContext(patch.dict(os.environ, REFRESH_TODAY="2026-12-27", GITHUB_OUTPUT=str(self.output),
                                     GITHUB_STEP_SUMMARY=os.path.join(tmp, "summary")))
        self.state = {s["name"]: {"last_success": "2026-12-26"} for s in refresh.load_registry()[1]}
        self.state["acnc"]["last_success"] = "2026-11-07"
        self.state["nz"]["last_success"] = "2026-11-08"
        self.args = SimpleNamespace(source="acnc", try_next_on_outage=True, dry_run=False)
        self.attempts = []

    def simulate(self, statuses):
        refresh.save_state({"sources": self.state})

        def execute(job):
            name = job.src["name"]
            self.attempts.append(name)
            status = statuses[name]
            job.o.update(status=status, message="Test result", added=0, removed=0, changed=0, total_before=1, total_after=1)
            return 0 if status == "unchanged" else 1

        with patch.object(refresh.Refresh, "execute", execute):
            return refresh.cmd_source(self.args)

    def test_fallback_records_the_actual_source_and_retries_outage_next_day(self):
        self.assertEqual(self.simulate({"acnc": "unavailable", "nz": "unchanged"}), 0)
        self.assertEqual(self.attempts, ["acnc", "nz"])
        outputs = dict(line.split("=", 1) for line in self.output.read_text().splitlines())
        self.assertEqual(outputs["source"], "nz")
        self.assertEqual(outputs["status"], "unchanged")
        refresh.cmd_record("skipped", False, outputs["source"])
        records = refresh.load_state()["sources"]
        self.assertEqual(records["acnc"]["last_success"], "2026-11-07")
        self.assertEqual(records["acnc"]["last_status"], "unavailable")
        self.assertEqual(records["acnc"]["cooldown_until"], "2026-12-28")
        self.assertEqual(records["nz"]["last_success"], "2026-12-27")

    def test_all_unavailable_stops_even_on_a_dry_run(self):
        self.args.dry_run = True
        self.state["stil"]["last_success"] = "2026-11-09"
        self.assertEqual(self.simulate({"acnc": "unavailable", "nz": "unavailable", "stil": "unavailable"}), 1)
        self.assertEqual(self.attempts, ["acnc", "nz", "stil"])
        self.assertEqual(refresh.load_state()["sources"], self.state)

    def test_manual_refresh_never_switches(self):
        self.args.try_next_on_outage = False
        self.assertEqual(self.simulate({"acnc": "unavailable"}), 1)
        self.assertEqual(self.attempts, ["acnc"])

    def test_fallback_failure_is_recorded_against_the_fallback(self):
        self.assertEqual(self.simulate({"acnc": "unavailable", "nz": "guard"}), 1)
        outputs = dict(line.split("=", 1) for line in self.output.read_text().splitlines())
        refresh.cmd_record("skipped", False, outputs["source"])
        records = refresh.load_state()["sources"]
        self.assertEqual(records["acnc"]["last_status"], "unavailable")
        self.assertEqual(records["nz"]["last_status"], "guard")
        self.assertEqual(records["nz"]["last_success"], "2026-11-08")

    def test_other_failures_stop_the_rotation(self):
        for status in ("guard", "failed", "refused", "transient"):
            with self.subTest(status=status):
                self.assertEqual(self.simulate({"acnc": status}), 1)


if __name__ == "__main__":
    unittest.main()

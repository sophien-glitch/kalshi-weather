"""Dec 7: GitHub skipped 4 of 10 scheduled updates, so it tries 4 times an hour and
later tries in the same hour cancel themselves before doing anything."""
import unittest
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "kalshi.yml"


class ScheduleTries(unittest.TestCase):
    def setUp(self):
        self.wf = yaml.safe_load(WF.read_text())
        self.on = self.wf.get("on", self.wf.get(True))

    def test_four_tries_an_hour_same_hours(self):
        crons = [c["cron"] for c in self.on["schedule"]]
        self.assertEqual(crons, ["7,22,37,52 11-23,0-6 * * *"])

    def test_check_runs_first_and_only_on_schedule(self):
        first = self.wf["jobs"]["update"]["steps"][0]
        self.assertEqual(first["if"], "github.event_name == 'schedule'")
        self.assertIn('.created_at < \\"$mine\\"', first["run"])
        self.assertIn("/cancel", first["run"])
        # Dec 7: a try bumped a waiting manual run with new code, then stopped itself because an
        # older run had started that hour. Only a run on the same code counts now.
        self.assertIn('.head_sha == \\"$GITHUB_SHA\\"', first["run"])

    def test_no_extra_jobs(self):
        # A separate gate job made a scheduled run fail to start on Dec 7.
        self.assertEqual(list(self.wf["jobs"]), ["update"])


if __name__ == "__main__":
    unittest.main()

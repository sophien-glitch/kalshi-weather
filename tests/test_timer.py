"""The update timer (timer/) must fire just before GitHub's backup schedule,
for the same hours, so the backup's gate can tell the update already started."""
import tomllib
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _fields(cron):
    minute, hour, *rest = cron.split()
    return int(minute), hour, rest


class TimerSchedule(unittest.TestCase):
    def setUp(self):
        self.timer = tomllib.loads((ROOT / "timer" / "wrangler.toml").read_text())["triggers"]["crons"]
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "kalshi.yml").read_text())
        on = wf.get("on", wf.get(True))
        self.github = [c["cron"] for c in on["schedule"]]
        self.inputs = on["workflow_dispatch"]["inputs"]

    def test_same_hours_three_minutes_earlier(self):
        self.assertEqual(len(self.timer), len(self.github))
        for t, g in zip(self.timer, self.github):
            tm, th, trest = _fields(t)
            gm, gh, grest = _fields(g)
            self.assertEqual((th, trest), (gh, grest))
            self.assertEqual(gm - tm, 3)

    def test_timer_input_exists(self):
        self.assertIn("timer", self.inputs)
        self.assertIs(self.inputs["timer"]["default"], False)

    def test_timer_only_starts_the_update_workflow(self):
        js = (ROOT / "timer" / "index.js").read_text()
        self.assertIn("/actions/workflows/${env.WORKFLOW}/dispatches", js)
        self.assertNotIn("kalshi.com", js)


if __name__ == "__main__":
    unittest.main()

import unittest


from tools.audit_v20 import ACTIONS, STYLES, drags, trial, geometry, playback, sweep, resources


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.events = [dict(event=e, gesture=i) for i in range(8) for e in ("press", "release")]
        self.rows = [dict(cycles=i+1, seconds=(i+1)*10, pid=1, costume=STYLES[i % 5],
                          action=ACTIONS[i % 7], private=1, handles=2, ws=3) for i in range(720)]
        self.summary = dict(complete=True, cycles=720, seconds=7200, pid=1)
        for key in ("private", "handles", "ws"):
            n = self.rows[0][key]
            self.summary[key] = dict(first30=n, last30=n, peak=n)

    def test_valid(self):
        self.assertEqual(trial(self.rows, self.summary), 720)
        self.assertEqual(drags(self.events), 8)

    def test_missing_or_wrong_cycle(self):
        with self.assertRaises(ValueError):
            trial(self.rows[:-1], self.summary)
        self.rows[30]["action"] = "idle"
        with self.assertRaises(ValueError):
            trial(self.rows, self.summary)

    def test_inconsistent_peak(self):
        self.rows[350]["handles"] = 500
        with self.assertRaises(ValueError):
            trial(self.rows, self.summary)

    def test_docking_or_mismatched_gesture(self):
        with self.assertRaises(ValueError):
            drags(self.events + [dict(event="dock_phase")])
        self.events[1]["gesture"] = 3
        with self.assertRaises(ValueError):
            drags(self.events)

    def test_same_screen_clicks(self):
        screens = [dict(bounds=dict(x=0, width=1000), scale=1),
                   dict(bounds=dict(x=1000, width=1000), scale=1.5)]
        click = dict(start=[300, 300], target=[300, 300], rect=[172, 172, 428, 428],
                     size=256, error_px=0)
        with self.assertRaisesRegex(ValueError, "no crossing"):
            geometry(screens, [click]*8)

    def test_empty_report(self):
        with self.assertRaises(ValueError):
            playback({}, {1.25, 1.5})

    def test_redistributed_frames(self):
        tracks = {i: dict(frames=[0]*n) for i, n in enumerate([126]*22+[152])}
        rows = [dict(costume=s, action=i, frames=len(t["frames"]), over_budget=0)
                for s in STYLES for i, t in tracks.items()]
        sweep(rows, tracks)
        rows[0]["frames"] += 126
        rows[1]["frames"] = 0
        with self.assertRaises(ValueError):
            sweep(rows, tracks)

    def test_growth_flag(self):
        self.assertEqual(resources(self.summary), [])
        self.summary["handles"].update(last30=20, peak=20)
        self.assertEqual(resources(self.summary), ["handles"])

    def test_one_hour_override_only_for_repeat(self):
        rows = self.rows[:360]
        self.summary.update(cycles=360, seconds=3600, complete=False)
        self.assertEqual(trial(rows, self.summary, one_hour=True), 360)
        with self.assertRaises(ValueError):
            trial(rows, self.summary)
        self.summary.update(cycles=359, seconds=3590)
        with self.assertRaises(ValueError):
            trial(rows[:-1], self.summary, one_hour=True)

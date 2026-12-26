import unittest
from tools.check_v20_release import performance, trend


class ReleaseChecks(unittest.TestCase):
    def test_abnormal_samples(self):
        for value in (0, -1, 151, float("nan")):
            rows = [{"user": 20} for _ in range(100)]
            rows[45]["user"] = value
            with self.assertRaises(ValueError):
                trend(rows, "user", 150, 8)

    def test_handle_growth(self):
        rows = [{"handles": 420 + n//4} for n in range(100)]
        with self.assertRaisesRegex(ValueError, "growth"):
            trend(rows, "handles", 650, 20)

    def test_steady_handles(self):
        rows = [{"handles": 420 + n%5} for n in range(100)]
        self.assertEqual(trend(rows, "handles", 650, 20)["peak"], 424)

    def test_bad_timing(self):
        screen = dict(seconds=4, fps=60, p95_ms=17, intervals_ms=[16.67]*239)
        performance(screen)
        for changes in (dict(seconds=1), dict(fps=5), dict(p95_ms=120),
                        dict(intervals_ms=[17]*30), dict(intervals_ms=[16.5]*238+[60])):
            with self.assertRaises(ValueError):
                performance(screen | changes)

from datetime import datetime, timedelta, timezone
import unittest

from tools.summarize_v05_trial import resource_windows


class TrialResources(unittest.TestCase):
    def test_time_windows_and_missing_samples(self):
        start = datetime(2026, 12, 13, tzinfo=timezone.utc)
        end = start + timedelta(days=3)
        rows = [{"utc": (start + timedelta(minutes=m)).isoformat(),
                 "handles": n, "private_bytes": n * 2**20}
                for m, n in [(0, 10), (55, 14), (60, 99), (4260, 16), (4320, 88)]]
        stats = resource_windows(rows, start, end)
        self.assertEqual(stats["first_hour"]["private_mib"], 12)
        self.assertEqual(stats["last_hour"]["handles"], 16)
        self.assertIsNone(stats["last_hour"]["working_set_mib"])
        self.assertIsNone(resource_windows(rows[:2], start, end)["last_hour"]["handles"])

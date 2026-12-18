from datetime import datetime, timedelta, UTC
from types import SimpleNamespace
import unittest

from tools.audit_targeted_quota import audit


class TargetedQuotaTests(unittest.TestCase):
    def setUp(self):
        self.events, self.history = [], []
        for i, status in enumerate(("fresh", "read_failed", "fresh", "fresh", "fresh")):
            ts = datetime(2026, 12, 15, tzinfo=UTC) + timedelta(minutes=i)
            if status == "fresh":
                self.history.append(SimpleNamespace(captured_at=ts, groups={"example": ()}))
            self.events.append(dict(event="quota_read", status=status, utc=ts.isoformat(),
                                    group_count=1, history_count=len(self.history)))

    def test_failure_interrupts_streak(self):
        partial = audit(self.events[:-1], self.history[:-1])
        self.assertFalse(partial["three_successes"])
        self.assertEqual(partial["latest_streak"], 2)
        complete = audit(self.events, self.history)
        self.assertTrue(complete["three_successes"])
        self.assertEqual(complete["recovery_seconds"], [60])

    def test_failure_must_not_add_history(self):
        self.events[1]["history_count"] += 1
        with self.assertRaisesRegex(ValueError, "count change"):
            audit(self.events, self.history)

    def test_timestamp_must_correspond_to_success(self):
        self.history[-1].captured_at += timedelta(minutes=1)
        with self.assertRaisesRegex(ValueError, "timestamp"):
            audit(self.events, self.history)

    def test_missing_or_extra_rows(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            audit(self.events, self.history[:-1])
        with self.assertRaisesRegex(ValueError, "Extra"):
            audit(self.events[:-1], self.history)

    def test_group_count_must_match(self):
        self.events[-1]["group_count"] = 2
        with self.assertRaisesRegex(ValueError, "Group count"):
            audit(self.events, self.history)

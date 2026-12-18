import json
import unittest
from datetime import datetime, timedelta, timezone

from quota_contract import QuotaState


def usage():
    return json.dumps({"command": {"data": {"groups": [
        {"name": name, "buckets": [{"window": "weekly", "remaining_fraction": value,
                                    "reset_time": "2026-12-14T20:00:00Z"}]}
        for name, value in (("Gemini", .62), ("Claude/GPT", .43))
    ]}}})


class QuotaFixtures(unittest.TestCase):
    def test_fetch_retains_groups_on_timeout_signout_offline_and_schema_change(self):
        state = QuotaState()
        self.assertTrue(state.refresh(usage))
        previous = state.groups
        self.assertEqual(previous["Gemini"][0].remaining_fraction, .62)
        self.assertEqual(previous["Claude/GPT"][0].remaining_fraction, .43)
        for failure, status in ((TimeoutError, "timeout"), (PermissionError, "signed_out"),
                                (ConnectionError, "offline"), (KeyError, "unsupported_response")):
            with self.subTest(status=status):
                def unavailable():
                    raise failure()
                self.assertFalse(state.refresh(unavailable))
                self.assertIs(state.groups, previous)
                self.assertEqual(state.status, status)
        self.assertTrue(state.refresh(usage))
        self.assertEqual(state.status, "fresh")

    def test_first_failure_leaves_groups_empty(self):
        state = QuotaState()
        self.assertFalse(state.refresh(lambda: '{}'))
        self.assertEqual(state.groups, {})
        self.assertIsNone(state.updated_at)

    def test_failed_refresh_retains_previous_reset_and_success_timestamp(self):
        first = datetime(2026, 12, 12, tzinfo=timezone.utc)
        times = iter((first, first + timedelta(minutes=2)))
        state = QuotaState(clock=lambda: next(times))
        self.assertTrue(state.refresh(usage))
        snapshot = state.groups
        unsuccessful = json.loads(usage())
        unsuccessful["status"] = "ERROR"
        self.assertFalse(state.refresh(lambda: json.dumps(unsuccessful)))
        self.assertIs(state.groups, snapshot)
        self.assertEqual(state.updated_at, first)
        self.assertEqual(state.groups["Gemini"][0].resets_at.isoformat(), "2026-12-14T20:00:00+00:00")
        self.assertTrue(state.refresh(usage))
        self.assertEqual(state.updated_at, first + timedelta(minutes=2))

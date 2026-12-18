from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import json
import unittest

from quota_card_state import QuotaSnapshot, project_quota_card
from quota_contract import Bucket, QuotaState


UPDATED = datetime(2026, 12, 12, 8, tzinfo=timezone.utc)
NOW = UPDATED + timedelta(minutes=20)
DAILY = Bucket("daily", 0.44, UPDATED + timedelta(days=1))
WEEKLY = Bucket("weekly", 0.31, UPDATED + timedelta(days=4))
FIVE_HOUR = Bucket("5h", 0.83, UPDATED + timedelta(hours=3))


class QuotaCardStateTests(unittest.TestCase):
    def project(self, **overrides):
        args = {
            "refresh_status": "empty",
            "latest_success": None,
            "selected_group": None,
            "history_groups": (),
            "now": NOW,
        }
        args.update(overrides)
        return project_quota_card(**args)

    def test_initial_empty_has_no_current_value_or_timestamp(self):
        card = self.project()
        self.assertEqual(card.source_status, "empty")
        self.assertEqual(card.groups, ())
        self.assertIsNone(card.selected)
        self.assertIsNone(card.selected_group)

    def test_refresh_without_snapshot_does_not_imply_a_reading(self):
        card = self.project(refresh_status="refreshing")
        self.assertEqual(card.refresh_status, "refreshing")
        self.assertEqual(card.source_status, "refreshing")
        self.assertIsNone(card.selected)

    def test_refresh_and_restored_snapshot_keep_actual_update_time(self):
        snapshot = QuotaSnapshot(UPDATED, {"Gemini": (FIVE_HOUR,)})
        for incoming, expected in (
            ("restored", "restored"), ("empty", "restored"),
            ("refreshing", "refreshing"), ("fresh", "fresh"),
        ):
            with self.subTest(status=incoming):
                card = self.project(refresh_status=incoming, latest_success=snapshot)
                self.assertEqual(card.refresh_status, incoming)
                self.assertEqual(card.source_status, expected)
                self.assertEqual(card.selected.source_status, expected)
                self.assertEqual(card.selected.updated_at.isoformat(), "2026-12-12T08:00:00+00:00")
                self.assertEqual(card.selected.age, timedelta(minutes=20))
                self.assertEqual(card.selected.primary_bucket.remaining_fraction, 0.83)

    def test_focus_uses_five_hour_without_discarding_other_resets(self):
        snapshot = QuotaSnapshot(UPDATED, {"Gemini": (DAILY, FIVE_HOUR, WEEKLY)})
        group = self.project(refresh_status="fresh", latest_success=snapshot).selected
        self.assertEqual(group.primary_bucket.window, "5h")
        self.assertEqual(
            [(bucket.window, bucket.resets_at.isoformat()) for bucket in group.buckets],
            [("daily", "2026-12-13T08:00:00+00:00"),
             ("5h", "2026-12-12T11:00:00+00:00"),
             ("weekly", "2026-12-16T08:00:00+00:00")],
        )

    def test_common_five_hour_spellings_focus_the_same_period(self):
        for window in ("5-hour", "5 hours", "5小时", "PT5H"):
            with self.subTest(window=window):
                bucket = Bucket(window, 0.83, FIVE_HOUR.resets_at)
                snapshot = QuotaSnapshot(UPDATED, {"Gemini": (DAILY, bucket)})
                group = self.project(refresh_status="fresh", latest_success=snapshot).selected
                self.assertEqual(group.primary_bucket.window, window)

    def test_present_selection_wins_and_first_bucket_is_the_fallback_period(self):
        snapshot = QuotaSnapshot(UPDATED, {"Gemini": (FIVE_HOUR,), "Claude/GPT": (DAILY, WEEKLY)})
        card = self.project(refresh_status="fresh", latest_success=snapshot,
                            selected_group="Claude/GPT")
        self.assertEqual(card.selected_group, "Claude/GPT")
        self.assertEqual(card.selected.primary_bucket.window, "daily")
        self.assertEqual(card.selected.primary_bucket.remaining_fraction, 0.44)

    def test_unknown_selection_falls_back_to_gemini_then_first_usable_live_group(self):
        for groups, expected in (
            ({"Claude/GPT": (DAILY,), "Gemini": (WEEKLY,)}, "Gemini"),
            ({"Gemini": (), "Other": (DAILY,), "Claude/GPT": (WEEKLY,)}, "Other"),
        ):
            with self.subTest(expected=expected):
                card = self.project(refresh_status="fresh",
                                    latest_success=QuotaSnapshot(UPDATED, groups),
                                    selected_group="Missing", history_groups=("Archived",))
                self.assertEqual(card.selected_group, expected)

    def test_selected_history_only_group_does_not_borrow_the_live_value(self):
        snapshot = QuotaSnapshot(UPDATED, {"Gemini": (FIVE_HOUR,)})
        card = self.project(refresh_status="timeout", latest_success=snapshot,
                            selected_group="Archived", history_groups=("Archived", "Gemini"))
        self.assertEqual(card.refresh_status, "timeout")
        self.assertEqual(card.selected_group, "Archived")
        self.assertEqual(card.source_status, "history_only")
        self.assertTrue(card.selected.has_history)
        self.assertEqual(card.selected.buckets, ())
        self.assertIsNone(card.selected.primary_bucket)
        self.assertIsNone(card.selected.updated_at)
        self.assertIsNone(card.selected.age)
        self.assertEqual([(g.name, g.has_history) for g in card.groups],
                         [("Gemini", True), ("Archived", True)])

    def test_historical_fallback_uses_gemini_then_first_known_group_without_live_data(self):
        for groups, expected in (
            (("Old", "Gemini", "Old"), "Gemini"),
            (("Old", "Archive", "Old"), "Old"),
        ):
            with self.subTest(expected=expected):
                card = self.project(selected_group="Missing", history_groups=groups)
                self.assertEqual(card.selected_group, expected)
                self.assertEqual([group.name for group in card.groups], list(groups[:2]))
                self.assertEqual(card.source_status, "history_only")

    def test_historical_gemini_does_not_displace_a_usable_live_group(self):
        snapshot = QuotaSnapshot(UPDATED, {"Other": (DAILY,)})
        card = self.project(refresh_status="fresh", latest_success=snapshot,
                            history_groups=("Gemini",))
        self.assertEqual(card.selected_group, "Other")
        self.assertEqual(card.source_status, "fresh")

    def test_damaged_history_warns_without_hiding_live_values(self):
        snapshot = QuotaSnapshot(UPDATED, {"Gemini": (FIVE_HOUR,)})
        card = self.project(refresh_status="fresh", latest_success=snapshot, history_damaged=True)
        self.assertTrue(card.history_damaged)
        self.assertEqual(card.source_status, "fresh")
        self.assertEqual(card.selected.primary_bucket.remaining_fraction, 0.83)
        self.assertFalse(card.selected.has_history)

    def test_damaged_history_can_still_expose_independently_known_group(self):
        card = self.project(selected_group="Archived", history_groups=("Archived",),
                            history_damaged=True)
        self.assertTrue(card.history_damaged)
        self.assertEqual(card.selected_group, "Archived")
        self.assertEqual(card.source_status, "history_only")
        self.assertTrue(card.selected.has_history)
        self.assertIsNone(card.selected.primary_bucket)

    def test_real_refresh_contract_timeout_keeps_last_success_and_only_success_is_eligible(self):
        state = QuotaState(clock=lambda: UPDATED)
        payload = json.dumps({"groups": [{"name": "Gemini", "buckets": [
            {"window": "weekly", "remaining_fraction": 0.31,
             "reset_time": "2026-12-16T08:00:00Z"},
            {"window": "5h", "remaining_fraction": 0.83,
             "reset_time": "2026-12-12T11:00:00Z"},
        ]}]})
        self.assertTrue(state.refresh(lambda: payload))
        snapshot = QuotaSnapshot(state.updated_at, state.groups)
        success = self.project(refresh_status=state.status, latest_success=snapshot)
        self.assertEqual(success.source_status, "fresh")

        def fail():
            raise TimeoutError

        self.assertFalse(state.refresh(fail))
        history = ["Gemini", "Archived"]
        timed_out = self.project(refresh_status=state.status, latest_success=snapshot,
                                 history_groups=history, now=NOW + timedelta(days=1))
        self.assertEqual(timed_out.refresh_status, "timeout")
        self.assertEqual(timed_out.source_status, "timeout_retained")
        self.assertEqual(timed_out.selected.updated_at, UPDATED)
        self.assertEqual(timed_out.selected.primary_bucket.remaining_fraction, 0.83)
        self.assertEqual(timed_out.selected.primary_bucket.resets_at.isoformat(),
                         "2026-12-12T11:00:00+00:00")
        self.assertEqual(timed_out.selected.age, timedelta(days=1, minutes=20))
        self.assertEqual(timed_out.selected.buckets, success.selected.buckets)
        self.assertEqual(history, ["Gemini", "Archived"])
        self.assertEqual(state.status, "timeout")
        self.assertEqual(state.updated_at, UPDATED)

    def test_timeout_without_previous_success_never_creates_a_reading(self):
        card = self.project(refresh_status="timeout")
        self.assertEqual(card.source_status, "timeout")
        self.assertIsNone(card.selected)

    def test_other_contract_failures_retain_value_without_claiming_freshness(self):
        snapshot = QuotaSnapshot(UPDATED, {"Gemini": (FIVE_HOUR,)})
        for status in ("signed_out", "offline", "unsupported_response"):
            with self.subTest(status=status):
                card = self.project(refresh_status=status, latest_success=snapshot)
                self.assertEqual(card.refresh_status, status)
                self.assertEqual(card.source_status, "retained")
                self.assertEqual(card.selected.primary_bucket.remaining_fraction, 0.83)
                self.assertEqual(self.project(refresh_status=status).source_status, "empty")

    def test_projection_and_snapshot_are_immutable_and_input_mutation_does_not_leak(self):
        groups = {"Gemini": (FIVE_HOUR,)}
        snapshot = QuotaSnapshot(UPDATED, groups)
        history = ["Gemini"]
        card = self.project(refresh_status="fresh", latest_success=snapshot, history_groups=history)
        groups["Gemini"] = (WEEKLY,)
        history.clear()
        with self.assertRaises(TypeError):
            snapshot.groups["Gemini"] = (WEEKLY,)
        with self.assertRaises(FrozenInstanceError):
            card.selected.has_history = False
        with self.assertRaises(FrozenInstanceError):
            card.groups = ()
        again = self.project(refresh_status="fresh", latest_success=snapshot, history_groups=("Gemini",))
        self.assertEqual(card, again)
        self.assertEqual(card.selected.primary_bucket.remaining_fraction, 0.83)
        self.assertTrue(card.selected.has_history)

    def test_naive_clock_inputs_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "now.*timezone-aware"):
            self.project(now=NOW.replace(tzinfo=None))
        with self.assertRaisesRegex(ValueError, "updated_at.*timezone-aware"):
            QuotaSnapshot(UPDATED.replace(tzinfo=None), {"Gemini": (FIVE_HOUR,)})

    def test_age_is_elapsed_time_in_any_supplied_offset_and_never_negative(self):
        updated = datetime.fromisoformat("2026-12-12T16:00:00+08:00")
        snapshot = QuotaSnapshot(updated, {"Gemini": (FIVE_HOUR,)})
        card = self.project(refresh_status="fresh", latest_success=snapshot)
        self.assertEqual(card.selected.updated_at.isoformat(), "2026-12-12T16:00:00+08:00")
        self.assertEqual(card.selected.age, timedelta(minutes=20))
        early = self.project(refresh_status="fresh", latest_success=snapshot,
                             now=UPDATED - timedelta(seconds=1))
        self.assertEqual(early.selected.age, timedelta(0))

    def test_unknown_refresh_status_is_not_mislabeled_fresh(self):
        with self.assertRaisesRegex(ValueError, "Unknown refresh status"):
            self.project(refresh_status="unrecognized")

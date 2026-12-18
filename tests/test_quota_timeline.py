import json
import unittest
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from quota_contract import Bucket

from quota_timeline import query_timeline


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic-history.json"
BEIJING = timezone(timedelta(hours=8))


def instant(value):
    return datetime.fromisoformat(value)


def bucket(fraction, reset, window="5h"):
    return Bucket(window, fraction, instant(reset))


def snapshot(captured, *buckets, group="Gemini"):
    return SimpleNamespace(captured_at=instant(captured), groups={group: buckets})


def query(snapshots, period="all", now="2026-03-31T15:00:00Z", display_tz=UTC):
    return query_timeline(
        snapshots, group="Gemini", window="5h", period=period, now=instant(now),
        display_tz=display_tz,
    )


class QuotaTimelineTests(unittest.TestCase):
    def test_fixture_keeps_same_local_day_points_and_exact_readings_in_order(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        snapshots = [
            snapshot(row["captured_at"], *(bucket(
                value["remaining_fraction"], value["resets_at"], value["window"],
            ) for value in row["groups"]["Gemini"]))
            for row in reversed(data)
        ]
        result = query(snapshots, display_tz=BEIJING)

        self.assertEqual([(p.captured_at.isoformat(), p.remaining_fraction, p.resets_at.isoformat())
                          for p in result.points], [
            ("2026-01-01T12:00:00+08:00", 0.55, "2026-01-01T13:00:00+08:00"),
            ("2026-01-01T14:00:00+08:00", 0.95, "2026-01-01T18:00:00+08:00"),
            ("2026-01-04T06:30:00+08:00", 0.43, "2026-01-04T08:00:00+08:00"),
        ])
        self.assertEqual(result.days[0].points, result.points[:2])
        self.assertEqual([d.day for d in result.days], [date(2026, 1, d) for d in range(1, 5)])
        self.assertEqual([len(d.points) for d in result.days], [2, 0, 0, 1])
        self.assertEqual([d.gaps[0].reason for d in result.days[1:3]], ["missing_day"] * 2)

    def test_seven_days_cross_local_midnight_month_end_and_ignore_future_samples(self):
        rows = [
            snapshot("2026-02-22T15:59:59Z", bucket(.11, "2026-03-03T00:00:00Z")),
            snapshot("2026-02-22T16:00:00Z", bucket(.123456789, "2026-03-03T00:00:00Z")),
            snapshot("2026-02-28T15:59:59Z", bucket(.3, "2026-03-03T00:00:00Z")),
            snapshot("2026-02-28T16:00:00Z", bucket(.4, "2026-03-03T00:00:00Z")),
            snapshot("2026-02-28T16:00:01Z", bucket(.5, "2026-03-03T00:00:00Z")),
        ]
        result = query(rows, period="7d", now="2026-02-28T16:00:00Z", display_tz=BEIJING)

        self.assertEqual(len(result.days), 7)
        self.assertEqual(result.days[0].day, date(2026, 2, 23))
        self.assertEqual(result.days[-2].day, date(2026, 2, 28))
        self.assertEqual(result.days[-1].day, date(2026, 3, 1))
        self.assertEqual([p.remaining_fraction for p in result.points], [.123456789, .3, .4])

    def test_thirty_days_walk_dates_instead_of_24_hour_intervals(self):
        rows = [
            snapshot("2026-02-14T15:59:59Z", bucket(.11, "2026-03-20T00:00:00Z")),
            snapshot("2026-02-14T16:00:00Z", bucket(.12, "2026-03-20T00:00:00Z")),
            snapshot("2026-03-15T00:30:00Z", bucket(.13, "2026-03-20T00:00:00Z")),
        ]
        result = query(rows, period="30d", now="2026-03-16T00:00:00Z", display_tz=BEIJING)

        self.assertEqual(len(result.days), 30)
        self.assertEqual(result.days[0].day, date(2026, 2, 15))
        self.assertEqual(result.days[-1].day, date(2026, 3, 16))
        self.assertEqual([p.remaining_fraction for p in result.points], [.12, .13])
        self.assertEqual(result.days[-1].gaps[0].reason, "missing_day")

    def test_empty_all_history_and_tokens_stay_unavailable(self):
        result = query([])
        self.assertEqual(result.days, ())
        self.assertEqual(result.segments, ())
        self.assertEqual(result.points, ())
        self.assertIsNone(result.total_tokens)
        empty_week = query([], period="7d")
        self.assertEqual(len(empty_week.days), 7)
        self.assertTrue(all(d.gaps[0].reason == "missing_day" for d in empty_week.days))

    def test_command_token_count_does_not_become_timeline_data(self):
        observed = snapshot("2026-03-01T03:00:00Z", bucket(.2, "2026-03-01T04:00:00Z"))
        observed.usage = {"total_tokens": 2000}
        self.assertIsNone(query([observed]).total_tokens)

    def test_same_day_scheduled_reset_breaks_segment_at_observation(self):
        after = snapshot("2026-03-01T04:30:00Z", bucket(.6, "2026-03-01T09:00:00Z"))
        before = snapshot("2026-03-01T03:00:00Z", bucket(.8, "2026-03-01T04:00:00Z"))
        result = query([after, before])

        self.assertEqual([s.points for s in result.segments], [(result.points[0],), (result.points[1],)])
        self.assertIsNone(result.segments[0].scheduled_reset_at)
        self.assertEqual(result.segments[1].scheduled_reset_at, instant("2026-03-01T04:00:00Z"))
        self.assertEqual(result.segments[1].points[0].captured_at, instant("2026-03-01T04:30:00Z"))

    def test_reset_bracket_is_open_at_previous_observation_closed_at_current(self):
        for old_reset, expected_segments in (("03", 1), ("04", 2)):
            with self.subTest(old_reset=old_reset):
                rows = [
                    snapshot("2026-03-01T03:00:00Z", bucket(.2, f"2026-03-01T{old_reset}:00:00Z")),
                    snapshot("2026-03-01T04:00:00Z", bucket(.9, "2026-03-01T08:00:00Z")),
                ]
                self.assertEqual(len(query(rows).segments), expected_segments)

    def test_new_schedule_or_balance_rise_does_not_create_reset(self):
        result = query([
            snapshot("2026-03-01T01:00:00Z", bucket(.17, "2026-03-01T05:00:00Z")),
            snapshot("2026-03-01T02:00:00Z", bucket(.79, "2026-03-01T08:00:00Z")),
        ])

        self.assertEqual(len(result.segments), 1)
        self.assertIsNone(result.segments[0].scheduled_reset_at)
        self.assertEqual([p.remaining_fraction for p in result.points], [.17, .79])

    def test_missing_group_and_window_interrupt_same_day_line(self):
        reset = "2026-03-01T09:00:00Z"
        result = query([
            snapshot("2026-03-01T01:00:00Z", bucket(.1, reset)),
            snapshot("2026-03-01T02:00:00Z", bucket(.2, reset), group="Gemini Other"),
            snapshot("2026-03-01T03:00:00Z", bucket(.3, reset)),
            snapshot("2026-03-01T04:00:00Z", bucket(.4, reset, window="weekly")),
            snapshot("2026-03-01T05:00:00Z", bucket(.5, reset)),
        ])

        self.assertEqual([g.reason for g in result.days[0].gaps], ["missing_group", "missing_window"])
        self.assertEqual([g.captured_at.hour for g in result.days[0].gaps], [2, 4])
        self.assertEqual([[p.remaining_fraction for p in s.points] for s in result.segments], [
            [.1], [.3], [.5],
        ])

    def test_no_local_sample_breaks_segments_without_synthesizing_a_point(self):
        result = query([
            snapshot("2026-03-01T05:00:00Z", bucket(.4, "2026-03-02T00:00:00Z")),
            snapshot("2026-03-03T05:00:00Z", bucket(.6, "2026-03-04T00:00:00Z")),
        ])

        self.assertEqual([len(s.points) for s in result.segments], [1, 1])
        self.assertEqual(result.days[1].points, ())
        self.assertEqual(result.days[1].gaps[0].reason, "missing_day")
        self.assertIsNone(result.days[1].gaps[0].captured_at)
        self.assertEqual(result.segments[1].scheduled_reset_at, instant("2026-03-02T00:00:00Z"))

    def test_all_stops_at_last_real_snapshot_even_when_future_inputs_exist(self):
        result = query([
            snapshot("2026-03-01T01:00:00Z", bucket(.1, "2026-03-01T05:00:00Z"), group="Other"),
            snapshot("2026-03-02T01:00:00Z", bucket(.2, "2026-03-02T05:00:00Z")),
            snapshot("2026-04-01T01:00:00Z", bucket(.3, "2026-04-01T05:00:00Z")),
        ])

        self.assertEqual([d.day for d in result.days], [date(2026, 3, 1), date(2026, 3, 2)])
        self.assertEqual(result.days[0].gaps[0].reason, "missing_group")
        self.assertEqual([p.remaining_fraction for p in result.points], [.2])

    def test_duplicate_buckets_are_marked_and_never_chosen_by_order(self):
        readings = (bucket(.4, "2026-03-01T06:00:00Z"), bucket(.8, "2026-03-01T07:00:00Z"))
        for order in (readings, readings[::-1]):
            with self.subTest(order=order):
                result = query([snapshot("2026-03-01T03:00:00Z", *order)])
                self.assertEqual(result.points, ())
                self.assertEqual(result.days[0].gaps[0].reason, "ambiguous_bucket")

    def test_identical_same_instant_inputs_coalesce_and_conflicts_leave_a_gap(self):
        reset = "2026-03-01T09:00:00Z"
        same = snapshot("2026-03-01T01:00:00Z", bucket(.1, reset))
        equivalent = snapshot("2026-02-28T20:00:00-05:00", bucket(.1, "2026-03-01T10:00:00+01:00"))
        self.assertEqual(len(query([same, equivalent]).points), 1)

        other = snapshot("2026-02-28T20:00:00-05:00", bucket(.2, reset))
        for ordered in ([same, other], [other, same]):
            with self.subTest(ordered=ordered):
                result = query(ordered)
                self.assertEqual(result.points, ())
                self.assertEqual(result.days[0].gaps[0].reason, "conflicting_snapshot")

    def test_spring_forward_still_covers_all_requested_local_dates(self):
        try:
            eastern = ZoneInfo("America/New_York")
        except ZoneInfoNotFoundError:
            self.skipTest("IANA time zone data is unavailable on this computer")

        rows = [snapshot("2026-03-08T05:12:00Z", bucket(.1, "2026-03-16T00:00:00Z"))]
        result = query(rows, period="7d", now="2026-03-14T04:01:00Z", display_tz=eastern)

        self.assertEqual(result.days[0].day, date(2026, 3, 8))
        self.assertEqual(result.days[-1].day, date(2026, 3, 14))
        self.assertEqual(len(result.points), 1)

    def test_dst_fold_orders_observations_and_compares_reset_in_absolute_time(self):
        try:
            eastern = ZoneInfo("America/New_York")
        except ZoneInfoNotFoundError:
            self.skipTest("IANA time zone data is unavailable on this computer")

        def folded(hour, minute, fold):
            return datetime(2026, 11, 1, hour, minute, tzinfo=eastern, fold=fold)

        rows = [
            SimpleNamespace(captured_at=folded(1, 15, 1), groups={
                "Gemini": (Bucket("5h", .7, folded(6, 0, 0)),),
            }),
            SimpleNamespace(captured_at=folded(1, 15, 0), groups={
                "Gemini": (Bucket("5h", .2, folded(1, 45, 0)),),
            }),
        ]
        result = query(rows, now="2026-11-01T06:30:00Z", display_tz=eastern)

        self.assertEqual([p.captured_at.isoformat() for p in result.points], [
            "2026-11-01T01:15:00-04:00", "2026-11-01T01:15:00-05:00",
        ])
        self.assertEqual(result.segments[1].scheduled_reset_at.isoformat(), "2026-11-01T01:45:00-04:00")

    def test_naive_timestamps_and_missing_display_zone_are_rejected(self):
        with self.assertRaises(ValueError):
            query([], now="2026-03-01T00:00:00")
        with self.assertRaises(ValueError):
            query([snapshot("2026-03-01T00:00:00", bucket(.2, "2026-03-01T01:00:00Z"))])
        with self.assertRaises(ValueError):
            query([snapshot("2026-03-01T00:00:00Z", bucket(.2, "2026-03-01T01:00:00"))])
        with self.assertRaises(TypeError):
            query([], display_tz=None)
        with self.assertRaises(ValueError):
            query([], period="8d")


if __name__ == "__main__":
    unittest.main()

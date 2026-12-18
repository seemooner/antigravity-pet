import copy
from datetime import datetime, timedelta, timezone, tzinfo
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quota_contract import Bucket, QuotaState
import quota_history as history


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic-history.json"
CAPTURE = datetime.fromisoformat("2026-01-01T12:00:00+08:00")
RESET = datetime.fromisoformat("2026-01-01T13:00:00+08:00")


class QuotaHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "quota.json"

    def test_missing_history_reads_empty_without_creating_a_file(self):
        self.assertEqual(history.read_history(self.path), ())
        self.assertFalse(self.path.exists())

    def test_read_chronologically_retains_reset_and_capture_offsets(self):
        rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
        rows[0]["captured_at"] = "2026-01-01T12:00:00+08:00"
        rows[0]["groups"]["Gemini"][0]["resets_at"] = "2026-01-01T13:00:00+08:00"
        self.path.write_text(json.dumps({"version": 1, "snapshots": rows[::-1]}), encoding="utf-8")

        points = history.read_history(self.path)

        self.assertEqual([item.captured_at.isoformat() for item in points], [
            "2026-01-01T12:00:00+08:00", "2026-01-01T06:00:00+00:00", "2026-01-03T22:30:00+00:00",
        ])
        self.assertEqual([point.groups["Gemini"][0] for point in points], [
            Bucket("5h", .55, RESET), Bucket("5h", .95, datetime.fromisoformat("2026-01-01T10:00:00Z")),
            Bucket("5h", .43, datetime.fromisoformat("2026-01-04T00:00:00Z")),
        ])
        self.assertEqual(points[0].groups["Gemini"][0].resets_at.isoformat(), RESET.isoformat())

    def test_snapshot_copies_groups_and_exposes_immutable_buckets(self):
        original = {"研究组": (Bucket("5h", 1, RESET),)}
        snapshot = history.QuotaSnapshot(CAPTURE, original)
        original["研究组"] = (Bucket("5h", .99, RESET),)
        original["new"] = (Bucket("5h", .4, RESET),)
        self.assertEqual(snapshot.groups, {"研究组": (Bucket("5h", 1.0, RESET),)})
        self.assertIs(type(snapshot.groups["研究组"][0].remaining_fraction), float)
        with self.assertRaises(TypeError):
            snapshot.groups["copy"] = ()
        with self.assertRaises(AttributeError):
            snapshot.groups["研究组"][0].window = "different"
        with self.assertRaises(AttributeError):
            snapshot.captured_at = RESET

    def test_snapshot_rejects_missing_or_ambiguous_inputs(self):
        build = history.QuotaSnapshot
        good = Bucket("5h", .2, RESET)
        for label, captured_at, groups in (
            ("naive capture", CAPTURE.replace(tzinfo=None), {"A": (good,)}),
            ("no capture", None, {"A": (good,)}),
            ("not a mapping", CAPTURE, None),
            ("no groups", CAPTURE, {}),
            ("blank group", CAPTURE, {" ": (good,)}),
            ("no buckets", CAPTURE, {"A": ()}),
            ("not bucket tuple", CAPTURE, {"A": "buckets"}),
            ("not a bucket", CAPTURE, {"A": ({"window": "5h"},)}),
            ("blank window", CAPTURE, {"A": (Bucket("", .4, RESET),)}),
            ("same group/window", CAPTURE, {"A": (good, Bucket("5h", .4, RESET))}),
            ("naive reset", CAPTURE, {"A": (Bucket("5h", .4, RESET.replace(tzinfo=None)),)}),
            ("not a reset", CAPTURE, {"A": (Bucket("5h", .4, None),)}),
            *((repr(value), CAPTURE, {"A": (Bucket("5h", value, RESET),)})
              for value in (True, "0.4", float("nan"), float("inf"), -.2, 1.1)),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                build(captured_at, groups)

    def test_read_rejects_corrupt_or_lossy_files(self):
        read = history.read_history
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cases = {
            "broken json": "{",
            "unknown version": '{"version": 3, "snapshots": []}',
            "bool version": '{"version": true, "snapshots": []}',
            "float version": '{"version": 1.0, "snapshots": []}',
            "legacy/bare list": "[]",
            "duplicate keys": '{"version": 1, "snapshots": [], "snapshots": []}',
            "wrong snapshots type": '{"version": 1, "snapshots": {}}',
            "unknown top-level key": '{"version": 1, "snapshots": [], "account": "redacted"}',
            "duplicate nested group": ('{"version":1,"snapshots":[{"captured_at":"2026-01-01T04:00:00Z",'
                                       '"groups":{"Gemini":[],"Gemini":[]}}]}'),
        }
        for name, change in (
            ("row extra field", lambda row, group, bucket: row.update(account="redacted")),
            ("naive capture", lambda row, group, bucket: row.update(captured_at="2026-01-01T04:00:00")),
            ("missing reset", lambda row, group, bucket: bucket.pop("resets_at")),
            ("overprecise reset", lambda row, group, bucket: bucket.update(resets_at="2026-01-01T05:00:00.1234567Z")),
            ("invalid offset", lambda row, group, bucket: bucket.update(resets_at="2026-01-01T05:00:00+08:60")),
            ("extra bucket field", lambda row, group, bucket: bucket.update(raw="redacted")),
            ("nonfinite fraction", lambda row, group, bucket: bucket.update(remaining_fraction=float("nan"))),
            ("duplicate window", lambda row, group, bucket: group.append(copy.deepcopy(bucket))),
        ):
            row = copy.deepcopy(fixture[0])
            change(row, row["groups"]["Gemini"], row["groups"]["Gemini"][0])
            cases[name] = json.dumps({"version": 1, "snapshots": [row]})
        for label, raw in cases.items():
            with self.subTest(label=label):
                self.path.write_text(raw, encoding="utf-8")
                with self.assertRaises(ValueError):
                    read(self.path)
                self.assertEqual(self.path.read_text(encoding="utf-8"), raw)


class FoldZone(tzinfo):
    """Test-only fall-back offset; does not require a zoneinfo database."""

    def utcoffset(self, moment):
        return timedelta(hours=-4 - moment.fold)


class QuotaHistoryWriteTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "quota.json"

    def test_out_of_order_distinct_observations_remain_chronological_and_sparse(self):
        rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
        rows.insert(2, {"captured_at": "2026-01-02T23:01:12-05:00", "groups": {
            "Gemini": [{"window": "5h", "remaining_fraction": .23, "resets_at": "2026-01-03T06:17:14Z"}],
        }})
        for row in reversed(rows):
            bucket, = row["groups"]["Gemini"]
            sample = history.QuotaSnapshot(datetime.fromisoformat(row["captured_at"]), {"Gemini": (
                Bucket(bucket["window"], bucket["remaining_fraction"], datetime.fromisoformat(bucket["resets_at"])),
            )})
            self.assertTrue(history.append_snapshot(self.path, sample))
        points = history.read_history(self.path)
        self.assertEqual([point.captured_at.isoformat() for point in points], [
            "2026-01-01T04:00:00+00:00", "2026-01-01T06:00:00+00:00",
            "2026-01-02T23:01:12-05:00", "2026-01-03T22:30:00+00:00",
        ])
        self.assertEqual([point.groups["Gemini"][0].remaining_fraction for point in points], [.55, .95, .23, .43])
        self.assertEqual([point.groups["Gemini"][0].resets_at.isoformat() for point in points], [
            "2026-01-01T05:00:00+00:00", "2026-01-01T10:00:00+00:00",
            "2026-01-03T06:17:14+00:00", "2026-01-04T00:00:00+00:00",
        ])

    def test_duplicate_at_equivalent_instants_and_different_group_bucket_order_is_a_noop(self):
        first = history.QuotaSnapshot(CAPTURE, {
            "Gemini": (Bucket("weekly", 1, RESET), Bucket("5h", .2, RESET)),
            "Claude/GPT": (Bucket("5h", .4, RESET),),
        })
        self.assertTrue(history.append_snapshot(self.path, first))
        self.assertTrue(history.append_snapshot(self.path, history.QuotaSnapshot(
            CAPTURE + timedelta(seconds=9), first.groups,
        )))
        before = self.path.read_bytes()
        before_mtime = self.path.stat().st_mtime_ns
        utc_reset = datetime.fromisoformat("2026-01-01T05:00:00Z")
        equivalent = history.QuotaSnapshot(datetime.fromisoformat("2026-01-01T04:00:00Z"), {
            "Claude/GPT": (Bucket("5h", .4, utc_reset),),
            "Gemini": (Bucket("5h", .2, utc_reset), Bucket("weekly", 1.0, utc_reset)),
        })
        self.assertFalse(history.append_snapshot(self.path, equivalent))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.path.stat().st_mtime_ns, before_mtime)

    def test_changed_reading_at_the_same_timestamp_is_not_dropped(self):
        for fraction in (0, 1):
            self.assertTrue(history.append_snapshot(self.path, history.QuotaSnapshot(
                CAPTURE, {"Gemini": (Bucket("5h", fraction, RESET),)},
            )))
        self.assertEqual([point.groups["Gemini"][0].remaining_fraction
                          for point in history.read_history(self.path)], [0, 1])

    def test_fall_back_wall_clock_does_not_hide_distinct_instants(self):
        wall_time = datetime(2026, 11, 1, 1, 30, tzinfo=FoldZone())
        groups = {"Gemini": (Bucket("5h", .2, RESET),)}
        later = history.QuotaSnapshot(wall_time.replace(fold=1), groups)
        earlier = history.QuotaSnapshot(wall_time, groups)
        self.assertTrue(history.append_snapshot(self.path, later))
        self.assertTrue(history.append_snapshot(self.path, earlier))
        self.assertEqual([point.captured_at.isoformat() for point in history.read_history(self.path)], [
            "2026-11-01T01:30:00-04:00", "2026-11-01T01:30:00-05:00",
        ])

    def test_subsecond_explicit_offset_round_trips_without_changing_the_instant(self):
        capture = CAPTURE.replace(tzinfo=timezone(timedelta(microseconds=-375000)))
        reset = RESET.replace(tzinfo=timezone(timedelta(microseconds=123456)))
        self.assertTrue(history.append_snapshot(self.path, history.QuotaSnapshot(
            capture, {"Gemini": (Bucket("5h", .2, reset),)},
        )))
        point, = history.read_history(self.path)
        self.assertEqual(point.captured_at.isoformat(), "2026-01-01T12:00:00-00:00:00.375000")
        self.assertEqual(point.groups["Gemini"][0].resets_at.isoformat(), "2026-01-01T13:00:00+00:00:00.123456")

    def test_corrupt_file_is_not_overwritten(self):
        self.path.write_bytes(b'{"version":1,"snapshots":[{}]}')
        with self.assertRaises(ValueError):
            history.append_snapshot(self.path, history.QuotaSnapshot(CAPTURE, {"Gemini": (Bucket("5h", .2, RESET),)}))
        self.assertEqual(self.path.read_bytes(), b'{"version":1,"snapshots":[{}]}')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_replacement_failure_keeps_old_history_and_cleans_temporary_file(self):
        original = history.QuotaSnapshot(CAPTURE, {"Gemini": (Bucket("5h", .2, RESET),)})
        self.assertTrue(history.append_snapshot(self.path, original))
        before = self.path.read_bytes()
        later = history.QuotaSnapshot(CAPTURE + timedelta(minutes=13), original.groups)

        def fail_replace(candidate, destination):
            self.assertEqual(Path(candidate).parent, self.path.parent)
            self.assertEqual(destination, self.path)
            self.assertEqual(len(history.read_history(candidate)), 2)
            self.assertEqual(self.path.read_bytes(), before)
            raise PermissionError("injected replacement failure")

        with patch("quota_history.os.replace", side_effect=fail_replace):
            with self.assertRaises(PermissionError):
                history.append_snapshot(self.path, later)
        self.assertEqual(history.read_history(self.path), (original,))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertTrue(history.append_snapshot(self.path, later))
        self.assertEqual(history.read_history(self.path), (original, later))

    def test_successful_refresh_uses_actual_success_time_and_failure_adds_no_point(self):
        record = history.record_refresh
        times = iter((CAPTURE, CAPTURE + timedelta(minutes=5)))
        state = QuotaState(clock=lambda: next(times))
        payload = json.dumps({"groups": [{"name": "Gemini", "buckets": [
            {"window": "5h", "remaining_fraction": .2, "reset_time": "2026-01-01T13:00:00+08:00"},
        ]}]})

        def timeout():
            raise TimeoutError

        self.assertFalse(record(self.path, state, refresh_succeeded=state.refresh(timeout)))
        self.assertFalse(self.path.exists())
        succeeded = state.refresh(lambda: payload)
        self.assertFalse(record(self.path, state, refresh_succeeded=False))
        self.assertFalse(self.path.exists())
        self.assertTrue(record(self.path, state, refresh_succeeded=succeeded))
        self.assertFalse(record(self.path, state, refresh_succeeded=state.refresh(timeout)))
        self.assertFalse(record(self.path, state, refresh_succeeded=succeeded))
        self.assertEqual(state.groups["Gemini"][0].remaining_fraction, .2)
        self.assertEqual(len(history.read_history(self.path)), 1)
        self.assertTrue(record(self.path, state, refresh_succeeded=state.refresh(lambda: payload)))
        self.assertEqual([point.captured_at.isoformat() for point in history.read_history(self.path)], [
            "2026-01-01T12:00:00+08:00", "2026-01-01T12:05:00+08:00",
        ])

    def test_v2_history_round_trip_with_full_none_reset_remains_v09_compatible(self):
        snap1 = history.QuotaSnapshot(CAPTURE, {
            "Gemini Models": (Bucket("5h", 1.0, None), Bucket("weekly", 0.85, RESET)),
        })
        snap2 = history.QuotaSnapshot(CAPTURE + timedelta(minutes=5), {
            "Gemini Models": (Bucket("5h", 0.9, RESET), Bucket("weekly", 1.0, None)),
            "Claude and GPT models": (Bucket("5h", 1.0, None),),
        })
        self.assertTrue(history.append_snapshot(self.path, snap1))
        self.assertTrue(history.append_snapshot(self.path, snap2))
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 2)
        loaded = history.read_history(self.path)
        self.assertEqual(loaded, (snap1, snap2))
        self.assertIsNone(loaded[0].groups["Gemini Models"][0].resets_at)
        self.assertEqual(loaded[0].groups["Gemini Models"][1].resets_at, RESET)

"""Project normalized quota snapshots into local days and unbroken plot segments."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Literal, Protocol

from quota_contract import Bucket


type Period = Literal["7d", "30d", "all"]
type GapReason = Literal[
    "missing_day", "missing_group", "missing_window", "ambiguous_bucket", "conflicting_snapshot",
]
type Reading = tuple[float, datetime | None] | GapReason


class Snapshot(Protocol):
    @property
    def captured_at(self) -> datetime: ...

    @property
    def groups(self) -> Mapping[str, Sequence[Bucket]]: ...


@dataclass(frozen=True)
class TimelinePoint:
    captured_at: datetime
    remaining_fraction: float
    resets_at: datetime | None


@dataclass(frozen=True)
class TimelineGap:
    reason: GapReason
    captured_at: datetime | None = None


@dataclass(frozen=True)
class TimelineDay:
    day: date
    points: tuple[TimelinePoint, ...]
    gaps: tuple[TimelineGap, ...]


@dataclass(frozen=True)
class TimelineSegment:
    points: tuple[TimelinePoint, ...]
    scheduled_reset_at: datetime | None


@dataclass(frozen=True)
class TimelineResult:
    days: tuple[TimelineDay, ...]
    segments: tuple[TimelineSegment, ...]
    total_tokens: None = field(default=None, init=False)

    @property
    def points(self) -> tuple[TimelinePoint, ...]:
        """All actual readings, ordered by capture instant."""
        return tuple(point for segment in self.segments for point in segment.points)


def _utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Expected a timezone-aware timestamp")
    return value.astimezone(UTC)


def _reading(snapshot: Snapshot, group: str, window: str) -> Reading:
    buckets = snapshot.groups.get(group)
    if buckets is None:
        return "missing_group"
    matches = [bucket for bucket in buckets if bucket.window == window]
    if not matches:
        return "missing_window"
    if len(matches) > 1:
        return "ambiguous_bucket"
    bucket = matches[0]
    return bucket.remaining_fraction, _utc(bucket.resets_at) if bucket.resets_at else None


def query_timeline(
    snapshots: Iterable[Snapshot], *, group: str, window: str, period: Period,
    display_tz: tzinfo, now: datetime,
) -> TimelineResult:
    """Select actual readings only; callers should draw lines within segments only."""
    lengths = {"7d": 7, "30d": 30, "all": None}
    if period not in lengths:
        raise ValueError("Expected period '7d', '30d', or 'all'")
    if not isinstance(display_tz, tzinfo):
        raise TypeError("Expected an explicit display time zone")
    now_utc = _utc(now)
    today = now_utc.astimezone(display_tz).date()
    length = lengths[period]
    first_day = None if length is None else date.fromordinal(max(1, today.toordinal() - length + 1))
    last_day = today

    by_instant: dict[datetime, set[Reading]] = defaultdict(set)
    for snapshot in snapshots:
        captured = _utc(snapshot.captured_at)
        if captured > now_utc:
            continue
        day = captured.astimezone(display_tz).date()
        if first_day is None or first_day <= day <= last_day:
            by_instant[captured].add(_reading(snapshot, group, window))

    day_points: dict[date, list[TimelinePoint]] = defaultdict(list)
    day_gaps: dict[date, list[TimelineGap]] = defaultdict(list)
    segments: list[TimelineSegment] = []
    segment_points: list[TimelinePoint] = []
    segment_reset = None

    def finish_segment() -> None:
        nonlocal segment_reset
        if segment_points:
            segments.append(TimelineSegment(tuple(segment_points), segment_reset))
            segment_points.clear()
            segment_reset = None

    previous_day = None
    previous_measurement: tuple[datetime, datetime | None] | None = None
    for captured, readings in sorted(by_instant.items()):
        local_capture = captured.astimezone(display_tz)
        day = local_capture.date()
        if previous_day is not None and abs((day - previous_day).days) > 1:
            finish_segment()
        previous_day = day

        if len(readings) != 1:
            reading = "conflicting_snapshot"
        else:
            (reading,) = readings
        if isinstance(reading, str):
            day_gaps[day].append(TimelineGap(reading, local_capture))
            finish_segment()
            continue

        fraction, reset = reading
        if previous_measurement is not None:
            before, old_reset = previous_measurement
            if old_reset is not None and before < old_reset <= captured:
                finish_segment()
                segment_reset = old_reset.astimezone(display_tz)
        point = TimelinePoint(local_capture, fraction, reset.astimezone(display_tz) if reset else None)
        day_points[day].append(point)
        segment_points.append(point)
        previous_measurement = captured, reset

    finish_segment()
    if first_day is None:
        days_with_snapshots = day_points.keys() | day_gaps.keys()
        if not days_with_snapshots:
            return TimelineResult((), ())
        first_day = min(days_with_snapshots)
        last_day = max(days_with_snapshots)

    days = []
    for offset in range((last_day - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        points = tuple(day_points.get(day, ()))
        gaps = tuple(day_gaps.get(day, ()))
        days.append(TimelineDay(day, points, gaps if points or gaps else (TimelineGap("missing_day"),)))
    return TimelineResult(tuple(days), tuple(segments))

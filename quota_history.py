"""Offline, local history of successful quota samples."""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from types import MappingProxyType

from quota_contract import Bucket, QuotaState


HistoryPath = str | os.PathLike[str]
_VERSION = 2
_TIMESTAMP = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?)"
    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]{1,6})?)?)"
)


def _fixed_time(value, field):
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a timezone-aware datetime")
    try:
        offset = value.utcoffset()
        if offset is None:
            raise ValueError(f"{field} must include a UTC offset")
        # Persist the observed offset, not a mutable or rule-based tzinfo object.
        # This also distinguishes the two occurrences of a DST fold by offset.
        fixed = value.replace(tzinfo=timezone(offset), fold=0)
        fixed.astimezone(timezone.utc)  # Reject instants outside datetime's UTC range.
        return fixed
    except (TypeError, OverflowError) as exc:
        raise ValueError(f"{field} has an invalid UTC offset or instant") from exc


@dataclass(frozen=True)
class QuotaSnapshot:
    captured_at: datetime
    groups: Mapping[str, tuple[Bucket, ...]]

    def __post_init__(self):
        captured_at = _fixed_time(self.captured_at, "captured_at")
        if not isinstance(self.groups, Mapping) or not self.groups:
            raise ValueError("A snapshot must contain quota groups")
        normalized = {}
        for name, buckets in self.groups.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("A quota group must have a nonempty name")
            if not isinstance(buckets, tuple) or not buckets:
                raise ValueError("Each quota group must have a nonempty bucket tuple")
            by_window = {}
            for bucket in buckets:
                if not isinstance(bucket, Bucket):
                    raise ValueError("Each quota bucket must be a Bucket")
                window, fraction = bucket.window, bucket.remaining_fraction
                if not isinstance(window, str) or not window.strip() or window in by_window:
                    raise ValueError(f"Invalid or repeated window for quota group {name!r}")
                if type(fraction) not in (int, float) or not 0 <= fraction <= 1:
                    raise ValueError("remaining_fraction must be a number between 0 and 1")
                reset = (None if fraction == 1 and bucket.resets_at is None
                         else _fixed_time(bucket.resets_at, "resets_at"))
                by_window[window] = Bucket(window, float(fraction or 0), reset)
            normalized[name] = tuple(by_window[window] for window in sorted(by_window))
        object.__setattr__(self, "captured_at", captured_at)
        object.__setattr__(self, "groups", MappingProxyType(normalized))


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate history JSON key: {key!r}")
        result[key] = value
    return result


def _require_fields(value, *fields):
    if not isinstance(value, dict) or value.keys() != set(fields):
        raise ValueError(f"Expected history object with fields: {', '.join(fields)}")


def _decode_time(value):
    match = _TIMESTAMP.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("Expected an ISO 8601 timestamp with UTC offset and up to six fractional digits")
    local, zone = match.groups()
    if zone == "Z":
        return datetime.fromisoformat(value)
    # datetime.fromisoformat treats an offset of less than one second as UTC.
    digits = time.fromisoformat(zone[1:])
    delta = timedelta(hours=digits.hour, minutes=digits.minute, seconds=digits.second,
                      microseconds=digits.microsecond)
    return datetime.fromisoformat(local).replace(tzinfo=timezone(-delta if zone[0] == "-" else delta))


def _decode_bucket(row, version):
    _require_fields(row, "window", "remaining_fraction", "resets_at")
    reset = row["resets_at"]
    if version == 1 or reset is not None:
        reset = _decode_time(reset)
    return Bucket(row["window"], row["remaining_fraction"], reset)


def _decode_snapshot(row, version):
    _require_fields(row, "captured_at", "groups")
    if not isinstance(row["groups"], dict):
        raise ValueError("Expected a history groups object")
    groups = {}
    for name, rows in row["groups"].items():
        if not isinstance(rows, list):
            raise ValueError("Expected a history buckets array")
        groups[name] = tuple(_decode_bucket(bucket, version) for bucket in rows)
    return QuotaSnapshot(_decode_time(row["captured_at"]), groups)


def _capture_in_utc(snapshot):
    return snapshot.captured_at.astimezone(timezone.utc)


def read_history(path: HistoryPath) -> tuple[QuotaSnapshot, ...]:
    """Read oldest-first; missing paths are empty, invalid files raise ValueError."""
    try:
        with Path(path).open(encoding="utf-8") as file:
            raw = json.load(file, object_pairs_hook=_no_duplicate_keys)
    except FileNotFoundError:
        return ()
    _require_fields(raw, "version", "snapshots")
    if type(raw["version"]) is not int or raw["version"] not in (1, _VERSION):
        raise ValueError("Unsupported quota history version")
    if not isinstance(raw["snapshots"], list):
        raise ValueError("Expected a history snapshots array")
    return tuple(sorted((_decode_snapshot(row, raw["version"]) for row in raw["snapshots"]), key=_capture_in_utc))


def _identity(snapshot):
    return (
        _capture_in_utc(snapshot),
        tuple((name, tuple((b.window, b.remaining_fraction, b.resets_at.astimezone(timezone.utc) if b.resets_at else None)
                           for b in buckets))
              for name, buckets in sorted(snapshot.groups.items())),
    )


def _encode_snapshot(snapshot):
    return {
        "captured_at": snapshot.captured_at.isoformat(),
        "groups": {
            name: [{"window": bucket.window, "remaining_fraction": bucket.remaining_fraction,
                    "resets_at": bucket.resets_at.isoformat() if bucket.resets_at else None} for bucket in buckets]
            for name, buckets in snapshot.groups.items()
        },
    }


def _write_history(path: Path, snapshots) -> None:
    document = {"version": _VERSION, "snapshots": [_encode_snapshot(item) for item in snapshots]}
    temporary_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as file:
            temporary_path = Path(file.name)
            json.dump(document, file, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        # A closed temporary file is required for replacement on Windows.
        os.replace(temporary_path, path)
        temporary_path = None  # The successful replacement moved the file.
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def append_snapshot(path: HistoryPath, snapshot: QuotaSnapshot, *, seed=()) -> bool:
    """Atomically save one snapshot; return False for an exact semantic duplicate."""
    if not isinstance(snapshot, QuotaSnapshot):
        raise ValueError("Expected a QuotaSnapshot")
    path = Path(path)
    history = read_history(path) if path.exists() else seed
    identity = _identity(snapshot)
    if any(_identity(previous) == identity for previous in history):
        return False
    ordered = sorted((*history, snapshot), key=_capture_in_utc)
    _write_history(path, ordered)
    return True


def merge_snapshots(path: HistoryPath, snapshots, *, seed=()) -> int:
    """Atomically merge deduplicated snapshots into path; return number newly added."""
    path = Path(path)
    history = read_history(path) if path.exists() else seed
    seen = {_identity(previous) for previous in history}
    added = []
    for snapshot in snapshots:
        if not isinstance(snapshot, QuotaSnapshot):
            raise ValueError("Expected a QuotaSnapshot")
        identity = _identity(snapshot)
        if identity not in seen:
            seen.add(identity)
            added.append(snapshot)
    if not added:
        return 0
    ordered = sorted((*history, *added), key=_capture_in_utc)
    _write_history(path, ordered)
    return len(added)


def record_refresh(path: HistoryPath, state: QuotaState, *, refresh_succeeded: bool, seed=()) -> bool:
    """Record the current refresh only if it succeeded and the state is fresh."""
    if refresh_succeeded is not True or state.status != "fresh":
        return False
    return append_snapshot(path, QuotaSnapshot(state.updated_at, state.groups), seed=seed)

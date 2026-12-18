"""Read-only preview and deduplicated import of legacy Bailong SQLite AG quota history."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from pathlib import Path
import sqlite3

from PySide6.QtCore import QLockFile

from quota_contract import Bucket
from quota_history import QuotaSnapshot, _identity, merge_snapshots, read_history

WINDOW_MAP = {
    "5小时": "5h",
    "5h": "5h",
    "一周": "weekly",
    "weekly": "weekly",
}
REQUIRED_COLUMNS = frozenset({"provider", "group_name", "window_name", "observed", "remaining", "resets"})


@dataclass(frozen=True)
class LegacyHistoryPreview:
    source_rows: int
    source_snapshots: int
    candidate_snapshots: int
    existing_snapshots: int
    new_snapshots: int
    duplicate_snapshots: int
    skipped_rows: int
    groups: tuple[str, ...]
    earliest: str | None
    latest: str | None


@dataclass(frozen=True)
class LegacyHistoryImportResult:
    preview: LegacyHistoryPreview
    added_snapshots: int
    target_path: Path


def _epoch_to_utc(value: object) -> datetime:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid epoch timestamp")
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


def _snapshot_signature(snapshot: QuotaSnapshot) -> tuple[tuple[str, tuple[tuple[str, float], ...]], ...]:
    return tuple(
        (name, tuple((bucket.window, bucket.remaining_fraction) for bucket in buckets))
        for name, buckets in sorted(snapshot.groups.items())
    )


def _downsample_snapshots(
    snapshots: tuple[QuotaSnapshot, ...],
    min_interval_seconds: int,
) -> tuple[QuotaSnapshot, ...]:
    if min_interval_seconds <= 0 or len(snapshots) <= 2:
        return snapshots
    kept: list[QuotaSnapshot] = []
    last_sig = None
    last_index = len(snapshots) - 1
    for idx, snapshot in enumerate(snapshots):
        sig = _snapshot_signature(snapshot)
        if idx == 0 or idx == last_index or sig != last_sig:
            kept.append(snapshot)
            last_sig = sig
            continue
        gap = (snapshot.captured_at - kept[-1].captured_at).total_seconds()
        if gap >= min_interval_seconds:
            kept.append(snapshot)
            last_sig = sig
    return tuple(kept)


def load_bailong_ag_snapshots(
    db_path: str | Path,
    *,
    min_interval_seconds: int = 300,
) -> tuple[tuple[QuotaSnapshot, ...], int, int, int]:
    """Read Bailong provider_quota_samples (provider='ag') read-only into normalized QuotaSnapshots."""
    path = Path(db_path)
    if path.is_symlink():
        raise ValueError("Refusing symlink database path")
    if not path.is_file():
        raise FileNotFoundError(f"Database not found: {path}")

    uri = path.resolve().as_uri() + "?mode=ro"
    grouped: dict[float, dict[str, dict[str, Bucket]]] = {}
    total_rows = 0
    skipped_rows = 0

    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "provider_quota_samples" not in tables:
                raise ValueError("Missing provider_quota_samples table")
            cols = {row[1] for row in db.execute("PRAGMA table_info(provider_quota_samples)")}
            if not REQUIRED_COLUMNS <= cols:
                raise ValueError("Unexpected provider_quota_samples schema")
            cursor = db.execute(
                "SELECT group_name, window_name, observed, remaining, resets "
                "FROM provider_quota_samples WHERE provider = 'ag' "
                "ORDER BY observed ASC, group_name ASC, window_name ASC"
            )
            for group_name, window_name, observed, remaining, resets in cursor:
                total_rows += 1
                try:
                    if not isinstance(group_name, str) or not group_name.strip():
                        raise ValueError
                    if not isinstance(window_name, str) or window_name not in WINDOW_MAP:
                        raise ValueError
                    window = WINDOW_MAP[window_name]
                    if type(remaining) not in (int, float) or not math.isfinite(remaining) or not 0 <= remaining <= 100:
                        raise ValueError
                    fraction = 1.0 if remaining == 100 else round(float(remaining) / 100.0, 6)
                    if type(observed) not in (int, float) or not math.isfinite(observed) or observed < 0:
                        raise ValueError
                    reset_dt = None if (resets is None and fraction == 1.0) else _epoch_to_utc(resets)
                    _epoch_to_utc(observed)
                except (ValueError, OverflowError, TypeError):
                    skipped_rows += 1
                    continue
                bucket = Bucket(window, fraction, reset_dt)
                by_group = grouped.setdefault(float(observed), {})
                by_window = by_group.setdefault(group_name.strip(), {})
                by_window[window] = bucket
    except sqlite3.Error as exc:
        raise ValueError(f"Failed to read legacy SQLite history: {exc}") from exc

    raw_snapshots: list[QuotaSnapshot] = []
    for observed in sorted(grouped):
        try:
            captured_at = _epoch_to_utc(observed)
            groups = {
                group_name: tuple(by_window[w] for w in sorted(by_window))
                for group_name, by_window in grouped[observed].items()
                if by_window
            }
            raw_snapshots.append(QuotaSnapshot(captured_at, groups))
        except (ValueError, OverflowError):
            skipped_rows += sum(len(by_window) for by_window in grouped[observed].values())

    all_snapshots = tuple(raw_snapshots)
    kept = _downsample_snapshots(all_snapshots, min_interval_seconds)
    return kept, total_rows, len(all_snapshots), skipped_rows


def _build_preview(
    candidates: tuple[QuotaSnapshot, ...],
    total_rows: int,
    source_snapshots: int,
    skipped_rows: int,
    target_path: Path,
) -> LegacyHistoryPreview:
    existing = read_history(target_path) if target_path.exists() else ()
    seen = {_identity(item) for item in existing}
    new_count = 0
    dup_count = 0
    group_names: set[str] = set()
    for snap in candidates:
        group_names.update(snap.groups.keys())
        ident = _identity(snap)
        if ident in seen:
            dup_count += 1
        else:
            seen.add(ident)
            new_count += 1
    earliest = candidates[0].captured_at.astimezone().isoformat(timespec="seconds") if candidates else None
    latest = candidates[-1].captured_at.astimezone().isoformat(timespec="seconds") if candidates else None
    return LegacyHistoryPreview(
        source_rows=total_rows,
        source_snapshots=source_snapshots,
        candidate_snapshots=len(candidates),
        existing_snapshots=len(existing),
        new_snapshots=new_count,
        duplicate_snapshots=dup_count,
        skipped_rows=skipped_rows,
        groups=tuple(sorted(group_names)),
        earliest=earliest,
        latest=latest,
    )


def preview_bailong_history(
    db_path: str | Path,
    target_path: str | Path,
    *,
    min_interval_seconds: int = 300,
) -> LegacyHistoryPreview:
    """Inspect legacy SQLite quota history without modifying any files."""
    candidates, total_rows, source_snapshots, skipped_rows = load_bailong_ag_snapshots(
        db_path, min_interval_seconds=min_interval_seconds,
    )
    return _build_preview(candidates, total_rows, source_snapshots, skipped_rows, Path(target_path))


def import_bailong_history(
    db_path: str | Path,
    target_path: str | Path,
    *,
    min_interval_seconds: int = 300,
) -> LegacyHistoryImportResult:
    """Safely merge legacy Bailong AG snapshots into quota-history-v2.json under QLockFile."""
    target = Path(target_path)
    candidates, total_rows, source_snapshots, skipped_rows = load_bailong_ag_snapshots(
        db_path, min_interval_seconds=min_interval_seconds,
    )
    preview = _build_preview(candidates, total_rows, source_snapshots, skipped_rows, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(target) + ".lock")
    if not lock.tryLock(0):
        raise OSError("历史文件正被使用，请稍后重试")
    try:
        added = merge_snapshots(target, candidates)
    finally:
        lock.unlock()
    return LegacyHistoryImportResult(preview=preview, added_snapshots=added, target_path=target)

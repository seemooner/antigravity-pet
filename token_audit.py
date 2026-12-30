"""Read only generation counters in the standalone Antigravity app. Experimental."""
from collections import Counter, OrderedDict
from stat import S_ISREG
from threading import Lock
from contextlib import closing
from pathlib import Path
import sqlite3
from datetime import datetime
import time


def varint(data, pos):
    result = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError
        byte = data[pos]
        pos += 1
        result |= (byte & 127) << shift
        if shift == 63 and byte > 1:
            raise ValueError
        if byte < 128:
            return result, pos
    raise ValueError


def fields(data, wanted):
    pos = 0
    found = {}
    while pos < len(data):
        tag, pos = varint(data, pos)
        key, wire = divmod(tag, 8)
        if not key:
            raise ValueError
        if wire == 0:
            value, pos = varint(data, pos)
        elif wire in (1, 2, 5):
            if wire == 2:
                size, pos = varint(data, pos)
            else:
                size = 8 if wire == 1 else 4
            if pos + size > len(data):
                raise ValueError
            value = data[pos:pos+size]
            pos += size
        else:
            raise ValueError
        if key in wanted:
            found[key] = value
    return found


def generation(raw):
    top = fields(memoryview(raw), {1, 2, 4})
    model = fields(top[1], {4, 9})
    usage = fields(model[4], {2, 3, 4, 5, 9, 10})
    if not usage or not all(type(v) is int and 0 <= v < 1_000_000_000 for v in usage.values()):
        raise ValueError
    identity = top.get(4)
    if not isinstance(identity, memoryview) or not 16 <= len(identity) <= 256:
        raise KeyError("identity")
    refs = top.get(2)
    first = None
    if isinstance(refs, memoryview) and refs:
        try:
            first, _ = varint(refs, 0)
        except ValueError:
            pass
    return bytes(identity), tuple(usage.get(i, 0) for i in (2, 3, 4, 5, 9, 10)), first


METRICS = ("input", "output", "cache_read", "cache_write")


def _candidate_time(raw, identity):
    """Keep both linked timestamps so the clock window can move between scans."""
    def stamp(value):
        data = fields(value, {1, 2})
        sec, ns = data[1], data.get(2, 0)
        if type(sec) is not int or type(ns) is not int or not 0 <= ns < 10**9:
            raise ValueError
        return sec, ns

    try:
        step = fields(memoryview(raw), {1, 8, 12})
        if step[12] != identity:
            return None
        start = stamp(step[1])
        end = stamp(step[8]) if 8 in step else None
        if end is not None and end < start:
            return None
        return start, end
    except (KeyError, ValueError, TypeError):
        return None


def _valid_time(times, now):
    if times is not None:
        start, end = times
        if 1609459200 <= start[0] <= (end or start)[0] <= now + 300:
            return start
    return None


def matched_time(raw, identity, now):
    return _valid_time(_candidate_time(raw, identity), now)


def _read_candidates(path, cancelled=None):
    if path.is_symlink():
        raise ValueError
    rows = []
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"gen_metadata", "trajectory_meta"} <= tables:
            raise ValueError
        ids = db.execute("SELECT DISTINCT trajectory_id FROM trajectory_meta LIMIT 2").fetchall()
        if len(ids) != 1 or not ids[0][0]:
            raise ValueError
        for idx, raw in db.execute("SELECT idx, CASE WHEN length(data)<=67108864 THEN data END FROM gen_metadata"):
            if cancelled is not None and cancelled.is_set():
                return []
            try:
                identity, usage, first = generation(raw)
                if type(idx) is not int or idx < 0:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                rows.append(None)
                continue
            ts = None
            if first is not None and first < 2**63 and "steps" in tables:
                step = db.execute("SELECT metadata FROM steps WHERE idx=? AND length(metadata)<=4194304 LIMIT 2",
                                  (first,)).fetchall()
                if len(step) == 1:
                    ts = _candidate_time(step[0][0], identity)
            rows.append(((ids[0][0], idx), identity, usage, ts))
    return rows


def _materialize_rows(candidates, now):
    rows = []
    for row in candidates:
        if row is None:
            rows.append(None)
        else:
            key, identity, usage, times = row
            rows.append((key, identity, usage, _valid_time(times, now)))
    return rows


def read_one(path, now, cancelled=None):
    return _materialize_rows(_read_candidates(path, cancelled), now)


def add_usage(bucket, usage):
    bucket["count"] += 1
    for label, value in zip(("input", "output", "cache_write", "cache_read"), usage):
        bucket[label] += value


def aggregate(rows, local_day=None):
    if local_day is None:
        local_day = lambda sec: datetime.fromtimestamp(sec).date().isoformat()
    counts = Counter()
    by_row, by_event, by_response = {}, {}, {}
    variants, conflicts, ambiguous = set(), set(), set()
    for row in rows:
        counts["rows"] += 1
        if row is None:
            counts["unusable"] += 1
            continue
        key, identity, usage, stamp = row
        if identity in by_response and by_response[identity] != usage:
            variants.add(identity)
        by_response[identity] = usage
        if key in by_row:
            counts["repeated_id"] += 1
            old_id, old_usage, old_stamp = by_row[key]
            if old_id != identity or old_usage != usage or (old_stamp and stamp and old_stamp != stamp):
                conflicts.add(key)
            if old_stamp:
                continue
        by_row[key] = identity, usage, stamp
    counts["response_ids_with_different_counts"] = len(variants)
    counts["conflicting_ids"] = len(conflicts)
    for key, (identity, usage, stamp) in by_row.items():
        if key in conflicts:
            continue
        # Only collapse copies across trajectories when the full instant is known.
        event = (identity, stamp) if stamp and stamp[1] else key
        if event in by_event:
            if by_event[event][0] != usage:
                ambiguous.add(event)
            else:
                counts["copied_events"] += 1
        by_event[event] = usage, stamp
    counts["ambiguous_events"] = len(ambiguous)
    days, unknown = {}, Counter()
    for event, (usage, stamp) in by_event.items():
        if event in ambiguous:
            continue
        counts["unique"] += 1
        counts["output_matches_parts"] += int(usage[1] == usage[4] + usage[5])
        add_usage(counts, usage)
        if stamp is None:
            add_usage(unknown, usage)
        else:
            add_usage(days.setdefault(local_day(stamp[0]), Counter()), usage)
    return {"scope": "local_app_estimate", **counts, "daily": dict(sorted(days.items())),
            "undated": dict(unknown)}


MAX_CACHE_ROWS = 100_000
_cache = OrderedDict()
_cache_lock = Lock()


def clear_cache():
    with _cache_lock:
        _cache.clear()


def _signature(path):
    parts = []
    for file in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        try:
            info = file.lstat()
        except FileNotFoundError:
            if file == path:
                raise
            parts.append(None)
            continue
        if not S_ISREG(info.st_mode):
            raise ValueError("Expected a regular database file")
        parts.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(parts)


def _publish(folder, entries, cancelled):
    # Replace this directory's snapshot only after a complete scan.
    with _cache_lock:
        if cancelled is not None and cancelled.is_set():
            return
        for path in list(_cache):
            if path.parent == folder:
                del _cache[path]
        _cache.update(entries)
        # Empty databases also consume one slot.
        size = sum(max(1, len(rows)) for _, rows in _cache.values())
        while size > MAX_CACHE_ROWS:
            _, (_, rows) = _cache.popitem(last=False)
            size -= max(1, len(rows))


def _evict(paths):
    if not paths:
        return
    with _cache_lock:
        for path in paths:
            _cache.pop(path, None)


def audit(folder, cancelled=None, *, now=None, use_cache=True):
    folder = folder.resolve()
    if not folder.is_dir():
        raise FileNotFoundError("未发现应用会话目录")
    if now is None:
        now = time.time()
    paths = sorted(folder.glob("*.db"))
    failed = 0
    failed_paths = []
    pending = {}
    rows = []
    for path in paths:
        if cancelled is not None and cancelled.is_set():
            return None
        try:
            before = _signature(path)
            cached = None
            if use_cache:
                with _cache_lock:
                    cached = _cache.get(path)
            if cached is not None and cached[0] == before:
                candidates = cached[1]
                if _signature(path) != before:
                    before = _signature(path)
                    candidates = tuple(_read_candidates(path, cancelled))
                    if cancelled is not None and cancelled.is_set():
                        return None
                    if _signature(path) != before:
                        raise ValueError("Database changed during read")
                stable = True
            else:
                candidates = tuple(_read_candidates(path, cancelled))
                if cancelled is not None and cancelled.is_set():
                    return None
                stable = before == _signature(path)
            if use_cache and stable and len(candidates) <= MAX_CACHE_ROWS:
                pending[path] = before, candidates
            rows.extend(_materialize_rows(candidates, now))
        except (OSError, sqlite3.Error, ValueError):
            failed += 1
            failed_paths.append(path)
    if cancelled is not None and cancelled.is_set():
        return None
    result = aggregate(rows)
    if cancelled is not None and cancelled.is_set():
        return None
    if use_cache:
        if failed == 0:
            _publish(folder, pending, cancelled)
        else:
            _evict(failed_paths)
    return dict(result, files=len(paths), read=len(paths)-failed, failed=failed,
                scanned_at=datetime.fromtimestamp(now).isoformat(timespec="seconds"))


if __name__ == "__main__":
    import json
    print(json.dumps(audit(Path.home()/".gemini"/"antigravity"/"conversations"), indent=2))

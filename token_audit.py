"""Read only generation counters from local Antigravity sessions. Experimental."""
from collections import Counter, OrderedDict
import ctypes
import os
import stat
from itertools import count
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
    _signature(path)
    rows = []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=.3)) as db:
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
    path = _local(path)
    phys_parent, mapping = _resolve_root(path.parent, allow_gemini_junction=True)
    phys = phys_parent / path.name
    before = _signature(phys)
    candidates = _read_candidates(phys, cancelled)
    if cancelled is not None and cancelled.is_set():
        return []
    _verify_root_mapping(path.parent, True, mapping)
    after = _signature(phys)
    if before[0][:2] != after[0][:2]:
        raise ValueError("File identity changed during read")
    return _materialize_rows(candidates, now)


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
DEFAULT_SOURCES = object()
_DRIVE_FIXED = 3
_REPARSE_MOUNT_POINT = 0xA0000003
_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
_cache = OrderedDict()
_cache_meta = {}
_cache_lock = Lock()
_generations = {}
_serial = count()


def default_folder():
    return Path.home() / ".gemini" / "antigravity" / "conversations"


def orca_sessions_root():
    roaming = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    return Path(roaming) / "orca" / "agy-sessions"


def _norm_key(path):
    return os.path.normcase(os.path.normpath(os.fspath(path)))


def _drive_type(drive):
    if os.name != "nt":
        return _DRIVE_FIXED
    fn = ctypes.windll.kernel32.GetDriveTypeW
    fn.argtypes = [ctypes.c_wchar_p]
    fn.restype = ctypes.c_uint
    return int(fn(drive + "\\"))


def _local(path):
    raw = os.fspath(path)
    if raw.startswith(("\\\\", "//")):
        raise ValueError("Expected a local path")
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts or path.anchor.startswith(("//", "\\\\")):
        raise ValueError("Expected an absolute local path")
    if os.name == "nt":
        drive = path.drive
        if len(drive) != 2 or drive[1] != ":" or not drive[0].isascii() or not drive[0].isalpha():
            raise ValueError("Expected a local drive")
        if any(":" in part for part in path.parts[1:]):
            raise ValueError("Expected a local drive")
    return path


def _require_fixed_drive(path):
    if os.name == "nt" and _drive_type(path.drive) != _DRIVE_FIXED:
        raise ValueError("Expected a local fixed drive")


def _is_reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_ATTR)


def _parse_junction_target(raw):
    if not isinstance(raw, str) or not raw:
        raise ValueError("Invalid junction target")
    if raw.startswith("\\\\?\\"):
        rest = raw[4:]
        if len(rest) < 3 or not rest[0].isascii() or not rest[0].isalpha() or rest[1:3] != ":\\":
            raise ValueError("Unsafe junction target")
        raw = rest
    elif raw.startswith(("\\\\", "//")):
        raise ValueError("Unsafe junction target")
    target = _local(raw)
    _require_fixed_drive(target)
    return target


def _is_gemini_mount_point(part, info, root, allow_gemini_junction):
    if os.name != "nt" or not allow_gemini_junction:
        return False
    if part == root or part.name.lower() != ".gemini":
        return False
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return False
    return getattr(info, "st_reparse_tag", None) == _REPARSE_MOUNT_POINT


def _check_local_path(path, *, expect_dir=False):
    path = _local(path)
    _require_fixed_drive(path)
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if _is_reparse(info):
            raise ValueError("Unsafe path")
        expected = stat.S_ISDIR if part != path or expect_dir else stat.S_ISREG
        if not expected(info.st_mode):
            raise ValueError("Unexpected file type")
    return info


def _resolve_root(root, *, allow_gemini_junction=False):
    root = _local(root)
    _require_fixed_drive(root)
    for part in (*reversed(root.parents), root):
        info = part.lstat()
        if _is_reparse(info):
            if not _is_gemini_mount_point(part, info, root, allow_gemini_junction):
                raise ValueError("Unsafe path")
            target = _parse_junction_target(os.readlink(part))
            physical = target.joinpath(*root.relative_to(part).parts)
            # Single-hop only: every component on target and remaining suffix must be non-reparse.
            phys_info = _check_local_path(physical, expect_dir=True)
            mapping = (part, (info.st_dev, info.st_ino), target, physical, (phys_info.st_dev, phys_info.st_ino))
            return physical, mapping
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Unexpected file type")
    phys_info = root.lstat()
    if _is_reparse(phys_info) or not stat.S_ISDIR(phys_info.st_mode):
        raise ValueError("Unsafe path")
    return root, (None, None, None, root, (phys_info.st_dev, phys_info.st_ino))


def _verify_root_mapping(logical_root, allow_gemini_junction, expected_mapping):
    physical, mapping = _resolve_root(logical_root, allow_gemini_junction=allow_gemini_junction)
    if mapping != expected_mapping:
        raise ValueError("Root mapping changed")
    return physical


def _signature(path):
    parts = []
    for idx, file in enumerate((path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm"))):
        try:
            info = _check_local_path(file)
        except FileNotFoundError:
            if file == path:
                raise
            parts.append(None)
            continue
        if idx == 2:
            # Read-only WAL queries update reader marks in -shm (bumping mtime_ns);
            # preserve reparse/identity checks on -shm while tracking data changes via .db and -wal.
            parts.append((info.st_dev, info.st_ino))
        else:
            parts.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(parts)


def _discover(sources, cancelled=None):
    if cancelled is not None and cancelled.is_set():
        return None
    items, failed_sources, failed_paths = [], set(), set()
    seen_paths, seen_ids = set(), set()
    found = False

    def databases(folder, source_tag, logical_root, allow_gj, mapping, bucket):
        with os.scandir(folder) as entries:
            for entry in entries:
                if cancelled is not None and cancelled.is_set():
                    return False
                if not entry.name.lower().endswith(".db"):
                    continue
                path = folder / entry.name
                try:
                    info = _check_local_path(path)
                    norm = _norm_key(path)
                    identity = (info.st_dev, info.st_ino)
                    if norm in seen_paths or (info.st_ino and identity in seen_ids):
                        continue
                    seen_paths.add(norm)
                    if info.st_ino:
                        seen_ids.add(identity)
                    bucket.append((source_tag, logical_root, allow_gj, mapping, path))
                except (OSError, ValueError):
                    failed_paths.add(path)
        return True

    for source_tag, logical_root, embedded, allow_gj in sources:
        if cancelled is not None and cancelled.is_set():
            return None
        if logical_root is None:
            continue
        try:
            physical_root, mapping = _resolve_root(logical_root, allow_gemini_junction=allow_gj)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            failed_sources.add(source_tag)
            failed_paths.add(logical_root)
            continue
        found = True
        bucket = []
        try:
            if not embedded:
                if not databases(physical_root, source_tag, logical_root, allow_gj, mapping, bucket):
                    return None
            else:
                with os.scandir(physical_root) as sessions:
                    for entry in sessions:
                        if cancelled is not None and cancelled.is_set():
                            return None
                        session = physical_root / entry.name
                        folder = session / "conversations"
                        try:
                            info = session.lstat()
                            if stat.S_ISREG(info.st_mode) and not _is_reparse(info):
                                continue
                            _check_local_path(session, expect_dir=True)
                            try:
                                _check_local_path(folder, expect_dir=True)
                            except FileNotFoundError:
                                # A session may not have created any conversations yet.
                                _check_local_path(session, expect_dir=True)
                                continue
                            if not databases(folder, source_tag, logical_root, allow_gj, mapping, bucket):
                                return None
                        except (OSError, ValueError):
                            failed_paths.add(session)
            _verify_root_mapping(logical_root, allow_gj, mapping)
            items.extend(bucket)
        except (OSError, ValueError):
            failed_sources.add(source_tag)
            failed_paths.add(logical_root)
    if cancelled is not None and cancelled.is_set():
        return None
    if not found and not failed_paths:
        raise FileNotFoundError("未发现应用会话目录")
    items.sort(key=lambda item: (_norm_key(item[4]), item[0]))
    return items, failed_sources, failed_paths


def discover_sources(primary=None, orca_root=None, cancelled=None, *, detailed=False):
    primary = _local(default_folder() if primary is None else primary)
    orca_root = _local(orca_sessions_root() if orca_root is None else orca_root)
    result = _discover((("primary", primary, False, True), ("orca", orca_root, True, False)), cancelled)
    if result is None:
        return None
    if detailed:
        return result
    items, _, failed_paths = result
    return [item[4] for item in items], failed_paths


def clear_cache():
    with _cache_lock:
        _cache.clear()
        _cache_meta.clear()
        _generations.clear()


def _key(domain, source_tag, logical_root, phys_path):
    if domain[0] == "single" and _norm_key(phys_path.parent) == _norm_key(logical_root):
        return phys_path
    return (domain, source_tag, phys_path)


def _commit(domain, generation, pending, failures, cancelled, *, failed_sources=()):
    failed_norm = {_norm_key(p) for p in failures}
    failed_src = set(failed_sources)
    with _cache_lock:
        if generation != _generations.get(domain) or (cancelled is not None and cancelled.is_set()):
            return
        for key in list(_cache):
            meta = _cache_meta.get(key)
            if meta is None:
                continue
            owner, src_tag, phys_path = meta
            if owner != domain:
                continue
            if (not failures and not failed_src) or src_tag in failed_src or (
                    _norm_key(phys_path) in failed_norm
                    or any(_norm_key(p) in failed_norm for p in phys_path.parents)):
                del _cache[key]
                _cache_meta.pop(key, None)
        if failures or failed_src:
            return
        for key, (entry, meta) in pending.items():
            _cache[key] = entry
            _cache_meta[key] = meta
        size = sum(max(1, len(rows)) for _, rows in _cache.values())
        while size > MAX_CACHE_ROWS:
            evicted, (_, rows) = _cache.popitem(last=False)
            _cache_meta.pop(evicted, None)
            size -= max(1, len(rows))


def audit_sources(primary=None, orca_root=None, cancelled=None, *, now=None, use_cache=True):
    primary = _local(default_folder() if primary is None else primary)
    orca_root = _local(orca_sessions_root() if orca_root is None else orca_root)
    domain = ("multi", _norm_key(primary), _norm_key(orca_root))
    return _scan(domain, lambda: discover_sources(primary, orca_root, cancelled=cancelled, detailed=True),
                 cancelled, now, use_cache)


def audit(folder, cancelled=None, *, now=None, use_cache=True):
    if folder is DEFAULT_SOURCES:
        return audit_sources(cancelled=cancelled, now=now, use_cache=use_cache)
    folder = _local(folder)
    domain = ("single", _norm_key(folder))
    return _scan(domain, lambda: _discover((("single", folder, False, True),), cancelled),
                 cancelled, now, use_cache)


def _scan(domain, discover, cancelled, now, use_cache):
    if cancelled is not None and cancelled.is_set():
        return None
    if use_cache:
        with _cache_lock:
            generation = _generations[domain] = next(_serial)
    discovered = discover()
    if discovered is None or (cancelled is not None and cancelled.is_set()):
        return None
    items, failed_sources, failures = discovered
    if now is None:
        now = time.time()
    pending, rows = {}, []
    read = 0
    for source_tag, logical_root, allow_gj, mapping, path in items:
        if cancelled is not None and cancelled.is_set():
            return None
        try:
            _verify_root_mapping(logical_root, allow_gj, mapping)
            key = _key(domain, source_tag, logical_root, path)
            before = _signature(path)
            cached, meta = None, None
            if use_cache:
                with _cache_lock:
                    cached = _cache.get(key)
                    meta = _cache_meta.get(key)
            hit = (cached is not None and cached[0] == before
                   and (meta is None or _norm_key(meta[2]) == _norm_key(path)))
            if hit:
                _verify_root_mapping(logical_root, allow_gj, mapping)
            if hit and _signature(path) == before:
                candidates = cached[1]
                stable = True
            else:
                if hit:
                    _verify_root_mapping(logical_root, allow_gj, mapping)
                    before = _signature(path)
                candidates = tuple(_read_candidates(path, cancelled))
                if cancelled is not None and cancelled.is_set():
                    return None
                _verify_root_mapping(logical_root, allow_gj, mapping)
                after = _signature(path)
                if before[0][:2] != after[0][:2]:
                    raise ValueError("Database identity changed during read")
                stable = before == after
                if hit and not stable:
                    raise ValueError("Database changed during read")
            if use_cache and stable and len(candidates) <= MAX_CACHE_ROWS:
                pending[key] = ((before, candidates), (domain, source_tag, path))
            rows.extend(_materialize_rows(candidates, now))
            read += 1
        except (OSError, sqlite3.Error, ValueError) as exc:
            if "Root mapping changed" in str(exc):
                failed_sources.add(source_tag)
            failures.add(path)
    result = aggregate(rows)
    if cancelled is not None and cancelled.is_set():
        return None
    if use_cache:
        _commit(domain, generation, pending, failures, cancelled, failed_sources=failed_sources)
    return dict(result, files=read + len(failures), read=read, failed=len(failures),
                scanned_at=datetime.fromtimestamp(now).isoformat(timespec="seconds"))


if __name__ == "__main__":
    import json
    print(json.dumps(audit_sources(), indent=2))

"""Summarize local V0.5 observations without printing raw quota values or input."""
from collections import Counter
from datetime import datetime, timedelta
import json
from pathlib import Path
from statistics import median
import sys


def rows(path):
    if path.is_file():
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                try:
                    yield json.loads(line.lstrip("\ufeff"))
                except json.JSONDecodeError:
                    continue  # A concurrent append can leave the last line incomplete.


def outcome(events, exit_code, active=False):
    if exit_code is None:
        return "running_at_last_sample" if active else "undetermined"
    if exit_code != 0 and "exception" in events:
        return "exception_observed"
    if exit_code == 0 and "event_loop_exit" in events and "about_to_quit" in events:
        return "requested" if "exit_request" in events else "normal"
    return "undetermined"


def resource_windows(live, start, end):
    """Use fixed time windows so outages cannot shift the baseline."""
    hour = timedelta(hours=1)
    result = {}
    for name, left, right in (("first_hour", start, start + hour),
                              ("last_hour", end - hour, end)):
        group = [row for row in live if left <= datetime.fromisoformat(row["utc"]) < right]
        stats = {"samples": len(group)}
        for key, scale, label in (("private_bytes", 2**20, "private_mib"),
                                  ("working_set_bytes", 2**20, "working_set_mib"),
                                  ("handles", 1, "handles")):
            values = [row[key] / scale for row in group if key in row]
            stats[label] = round(median(values), 1) if values else None
        result[name] = stats
    return result


def summarize(folder):
    cfg = json.loads((folder / "trial.json").read_text("utf-8-sig"))
    end = datetime.fromisoformat(cfg["ends_at"])
    progress = {}
    if (folder / "cumulative.enabled").exists():
        progress = json.loads((folder / "progress.json").read_text("utf8"))
        end = datetime.now(end.tzinfo)
    starts = {record["trace"]: datetime.fromisoformat(record["utc"])
              for record in rows(folder / "starts.jsonl")}
    samples = list(rows(folder / "samples.jsonl"))
    live = [sample for sample in samples if sample["alive"]]
    exits = {r["trace"]: r["code"] for r in rows(folder / "exits.jsonl")}
    sessions = []
    paths = set(folder.glob("window-*.jsonl")) | {folder / name for name in starts}
    for path in sorted(paths):
        events = {}
        active = bool(samples and samples[-1]["alive"] and samples[-1]["pid"] == cfg["pid"]
                      and path.name == Path(cfg["trace"]).name
                      and datetime.fromisoformat(samples[-1]["utc"]) >= starts.get(path.name, end))
        start = None
        first = None
        timeout = None
        recoveries = []
        states = Counter()
        previous_count = None
        timeouts_with_new_history = 0
        epoch = starts.get(path.name)
        for row in rows(path):
            if row.get("utc") and datetime.fromisoformat(row["utc"]) >= end:
                break
            if row.get("event") in ("startup", "window_ready", "exit_request", "session_end_request",
                                    "window_close", "exception", "about_to_quit", "event_loop_exit"):
                events[row["event"]] = row
            if start is None or row.get("event") == "window_ready":
                start = row.get("monotonic_ns")
            if row.get("event") != "quota_read":
                continue
            status = row["status"]
            stamp = row["monotonic_ns"]
            since_start = (stamp - start) / 1e9
            if epoch and epoch + timedelta(seconds=since_start) >= end:
                break
            states[status] += 1
            if first is None:
                first = {"status": status, "seconds_from_first_window_event":
                         round(since_start, 2), "group_count": row.get("group_count")}
            count = row.get("history_count")
            if status == "timeout" and count is not None and count > (previous_count or 0):
                if previous_count is not None:
                    timeouts_with_new_history += 1
            previous_count = count
            if status == "timeout" and timeout is None:
                timeout = stamp
            elif status == "fresh" and timeout is not None:
                recoveries.append(round((stamp - timeout) / 1e9, 2))
                timeout = None
        code = exits.get(path.name)
        sessions.append({"trace": path.name, "exit_code": code,
                         "outcome": outcome(events, code, active), "lifecycle": events, "first_read": first, "read_states": dict(states),
                         "timeout_to_fresh_s": recoveries, "timeout_open": timeout is not None,
                         "timeouts_with_new_history": timeouts_with_new_history})

    times = [datetime.fromisoformat(sample["utc"]) for sample in samples]
    boundaries = [datetime.fromisoformat(cfg["started_at"]), *times, min(datetime.now(end.tzinfo), end)]
    gaps = [{"after": a.isoformat(), "before": b.isoformat()}
            for a, b in zip(boundaries, boundaries[1:]) if (b - a).total_seconds() > 420]
    memory = [sample["working_set_bytes"] / 2**20 for sample in live]
    private = [sample["private_bytes"] / 2**20 for sample in live]
    return {"package_sha256": cfg.get("package_sha256"), "version": cfg.get("version"),
            "resource_medians": resource_windows(live, boundaries[0], end),
            "system_events": list(rows(folder / "system.jsonl")),
            "started_at": cfg["started_at"], "ends_at": end.isoformat() if progress else cfg["ends_at"], **progress, "samples": len(samples),
            "alive_samples": len(live), "unknown_or_missing_samples": len(samples) - len(live),
            "sampling_gaps_over_7min": len(gaps), "sampling_gaps": gaps,
            "not_responding_samples": sum(not sample["responding"] for sample in live
                                          if sample["has_main_window"]),
            "working_set_median_mib": round(median(memory), 1) if memory else None,
            "working_set_peak_mib": round(max(memory), 1) if memory else None,
            "private_memory_peak_mib": round(max(private), 1) if private else None,
            "last_sample_at": samples[-1]["utc"] if samples else None, "sessions": sessions}


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1])), ensure_ascii=False, indent=2))

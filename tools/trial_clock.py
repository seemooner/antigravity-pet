from datetime import datetime
import json
from pathlib import Path
import sys

TARGET = 24 * 3600


def elapsed(samples, events):
    stops = sorted(datetime.fromisoformat(e["utc"]) for e in events
                   if e.get("id") in (42, 506, 6006, 7002))
    total = 0.0
    for a, b in zip(samples, samples[1:]):
        if not (a["alive"] and b["alive"] and a["pid"] == b["pid"]):
            continue
        left, right = (datetime.fromisoformat(x["utc"]) for x in (a, b))
        seconds = (right - left).total_seconds()
        if 0 < seconds <= 420 and not any(left < t <= right for t in stops):
            total += seconds
    return int(total)


if __name__ == "__main__":
    from summarize_v05_trial import rows
    root = Path(sys.argv[1])
    seconds = elapsed(list(rows(root / "samples.jsonl")), rows(root / "system.jsonl"))
    progress = dict(active_seconds=seconds, target_seconds=TARGET,
                    remaining_seconds=max(0, TARGET-seconds))
    tmp = root / "progress.tmp"
    tmp.write_text(json.dumps(progress), encoding="utf8")
    tmp.replace(root / "progress.json")
    print(seconds)

"""Audit an isolated live quota run without emitting group names or readings."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quota_history import read_history


def audit(events, history):
    reads = [e for e in events if e["event"] == "quota_read"]
    successes = streak = longest = 0
    failure = None
    recovered = []
    for event in reads:
        stamp = datetime.fromisoformat(event["utc"])
        if event["status"] == "fresh":
            if successes >= len(history):
                raise ValueError("Successful read missing from history")
            snap = history[successes]
            if abs((stamp - snap.captured_at).total_seconds()) > 5:
                raise ValueError("History timestamp does not match successful read")
            if not snap.groups or len(snap.groups) != event["group_count"]:
                raise ValueError("Group count mismatch")
            successes += 1
            streak += 1
            longest = max(streak, longest)
            if failure is not None:
                recovered.append(round((stamp - failure).total_seconds(), 2))
                failure = None
        else:
            streak = 0
            if failure is None:
                failure = stamp
        if successes != event["history_count"]:
            raise ValueError("Unexpected history count change")
    if len(history) != successes:
        raise ValueError("Extra records in history")
    return dict(statuses=dict(Counter(e["status"] for e in reads)),
                history_rows=successes, latest_streak=streak, longest_streak=longest,
                recovery_seconds=recovered, last_event=reads[-1]["utc"] if reads else None,
                three_successes=longest >= 3)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text("utf8").splitlines()]
    process = json.loads((folder / "process.json").read_text("utf-8-sig"))
    if not events or events[0]["version"] != "1.0.1-local" or any(
            event["pid"] != process["pid"] for event in events):
        raise ValueError("Unexpected trial identity")
    print(json.dumps(audit(events, read_history(folder / "quota-history.json")), indent=2))

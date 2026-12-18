"""Check the installed build with real CLI and a disposable, isolated profile."""
from pathlib import Path
import json
import subprocess
import sys
import time

from check_instance import close, wait_for
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quota_history import read_history


def verify(exe, root):
    root.mkdir(parents=True, exist_ok=False)
    history = root / "quota-history.json"
    log = root / "events.jsonl"
    proc = subprocess.Popen([str(exe), "--diagnostics", str(log), "--preferences",
                             str(root / "prefs.ini"), "--quota-history", str(history)])
    try:
        wait_for(log, "window_ready")
        deadline = time.monotonic() + 112
        seen = 0
        while time.monotonic() < deadline and proc.poll() is None:
            events = [json.loads(line) for line in log.read_text("utf8").splitlines()
                      if line.endswith("}")]
            reads = [e for e in events if e["event"] == "quota_read"]
            for event in reads[seen:]:
                print(event["version"], event["status"], event["group_count"], flush=True)
                if event["status"] == "fresh":
                    snapshots = read_history(history)
                    assert len(snapshots) == 1 and len(snapshots[0].groups) == event["group_count"] > 0
                    buckets = [b for group in snapshots[0].groups.values() for b in group]
                    assert all(b.remaining_fraction == 1 for b in buckets if b.resets_at is None)
                    print("PASS stored windows", len(buckets), "without reset",
                          sum(b.resets_at is None for b in buckets))
                    return
            seen = len(reads)
            time.sleep(.25)
        raise AssertionError("No fresh quota before deadline")
    finally:
        if proc.poll() is None and log.exists():
            close(log)
            assert proc.wait(timeout=10) == 0


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

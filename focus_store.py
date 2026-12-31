"""Local, aggregate-only focus history, independent of companion state."""
import json
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile


def empty():
    return dict(version=1, total_sessions=0, total_minutes=0, daily={})


def count(value):
    return type(value) is int and value >= 0


def valid(data):
    if not isinstance(data, dict) or data.keys() != empty().keys():
        return False
    if not count(data["version"]) or data["version"] != 1 or not isinstance(data["daily"], dict):
        return False
    for day, row in data["daily"].items():
        if date.fromisoformat(day).isoformat() != day or not isinstance(row, dict):
            return False
        if row.keys() != {"sessions", "minutes"} or not all(map(count, row.values())):
            return False
    for key in ("sessions", "minutes"):
        total = data["total_" + key]
        if not count(total) or total < sum(row[key] for row in data["daily"].values()):
            return False
    return True


class FocusStore:
    def __init__(self, state_path=None, today=date.today):
        self.path = Path(state_path).with_suffix(".focus.json") if state_path is not None else None
        self.today = today
        self.data = empty()
        self.pruned_on = None
        self.read_failed = self.write_failed = False
        if self.path is not None:
            try:
                data = json.loads(self.path.read_text(encoding="utf8"))
                if not valid(data):
                    raise ValueError("Invalid focus history")
                self.data = data
                self.prune()
            except FileNotFoundError:
                pass
            except (OSError, ValueError, RecursionError):
                self.read_failed = True

    def prune(self):
        today = self.today()
        self.pruned_on = today
        first = (today - timedelta(days=89)).isoformat()
        self.data["daily"] = {k: v for k, v in self.data["daily"].items()
                              if first <= k <= today.isoformat()}

    def window(self, days):
        if type(days) is not int or days not in (28, 90):
            raise ValueError("Expected 28 or 90 days")
        if self.read_failed:
            return []
        today = self.today()
        result = []
        for offset in reversed(range(days)):
            day = today - timedelta(days=offset)
            row = self.data["daily"].get(day.isoformat(), {})
            result.append((day, row.get("sessions", 0), row.get("minutes", 0)))
        return result

    def streak(self, goal_minutes=0, *, rows=None):
        rows = self.window(90) if rows is None else rows
        if not rows:
            return 0, 0, False
        run = best = previous = 0
        for _, sessions, minutes in rows:
            met = minutes >= goal_minutes if goal_minutes > 0 else sessions > 0
            previous, run = run, run + 1 if met else 0
            best = max(best, run)
        return run or previous, best, bool(run)

    def summary(self):
        if self.read_failed:
            return "专注记录不可用", ""
        if self.today() != self.pruned_on:
            self.prune()
        day = self.data["daily"].get(self.pruned_on.isoformat(), {})
        warning = "（未保存）" if self.write_failed else ""
        return (f"今日专注 {day.get('sessions', 0)} 轮 · {day.get('minutes', 0)} 分钟{warning}",
                f"累计专注 {self.data['total_sessions']} 轮 · {self.data['total_minutes']} 分钟")

    def record(self, day, minutes):
        if self.read_failed:
            return
        row = self.data["daily"].setdefault(day.isoformat(), dict(sessions=0, minutes=0))
        for key, delta in (("sessions", 1), ("minutes", minutes)):
            row[key] += delta
            self.data["total_" + key] += delta
        self.prune()
        self.write_failed = not self._save(self.data)

    def reset(self):
        data = empty()
        if not self._save(data):
            self.write_failed = True
            return False
        self.data = data
        self.read_failed = self.write_failed = False
        return True

    def _save(self, data):
        if self.path is None:
            return True
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile("w", dir=self.path.parent, delete=False, encoding="utf8") as out:
                temp = Path(out.name)
                json.dump(data, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, self.path)
            return True
        except (OSError, ValueError):
            if temp:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
            return False

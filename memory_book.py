"""Explicit local preferences and bounded day summaries. Never receives chat text."""
from datetime import date, datetime
from pathlib import Path
import json
import time
from PySide6.QtCore import QIODevice, QSaveFile
from pet_behavior import MOODS

KINDS = {"tap": "轻触", "manual": "动作", "quota": "星盘", "peek": "探头", "chat": "闲聊"}
LIKES = {"": "随心", "wave_both": "双手挥手", "drink": "喝饮料", "stretch_rub": "伸懒腰"}
FLAGS = ("remember", "continue_mood", "diary", "invite")


def empty():
    return dict.fromkeys(FLAGS, False) | dict(favorite="", day="", mood="", stamp=0, days={})


def validate(data):
    if not isinstance(data, dict) or data.keys() != empty().keys():
        raise ValueError
    if any(type(data[k]) is not bool for k in FLAGS) or data["favorite"] not in LIKES:
        raise ValueError
    if not isinstance(data["day"], str):
        raise ValueError
    if data["day"]:
        parsed = datetime.strptime("2000-" + data["day"], "%Y-%m-%d")
        if parsed.strftime("%m-%d") != data["day"]:
            raise ValueError
    if (data["mood"] not in ("", *MOODS)
            or type(data["stamp"]) is not int or not 0 <= data["stamp"] < 253402300800):
        raise ValueError
    if not isinstance(data["days"], dict) or len(data["days"]) > 30:
        raise ValueError
    for day, row in data["days"].items():
        date.fromisoformat(day)
        if not isinstance(row, dict) or not row.keys() <= KINDS.keys():
            raise ValueError
        if any(type(v) is not int or not 0 <= v <= 999999 for v in row.values()):
            raise ValueError


class MemoryBook:
    def __init__(self, path):
        self.path = Path(path).with_suffix(".memory.json") if path else None
        self.revision = 0
        self.data = empty()
        self.error = ""
        self.read_failed = False
        self.retry_after = 0
        self.last_contact = time.monotonic()
        if self.path:
            try:
                if self.path.stat().st_size > 32768:
                    raise ValueError
                data = json.loads(self.path.read_text("utf8"))
                validate(data)
                self.data = data
            except FileNotFoundError:
                pass
            except (ValueError, TypeError, OSError, RecursionError):
                self.read_failed = True
                self.error = "记录读取失败，已暂停记录。请先备份，再清空本页数据。"

    def save(self, data):
        if self.read_failed:
            return False
        return self._write(data)

    def clear(self):
        """Replace the record after the caller explicitly confirms a reset."""
        if not self._write(empty()):
            return False
        self.revision += 1
        return True

    def _write(self, data):
        validate(data)
        if self.path:
            out = QSaveFile(str(self.path))
            payload = json.dumps(data, ensure_ascii=False).encode("utf8")
            if not out.open(QIODevice.WriteOnly) or out.write(payload) != len(payload) or not out.commit():
                self.error = "保存失败，原记录保留。请检查本地目录权限。"
                self.retry_after = time.monotonic() + 30
                return False
        self.data = data
        self.error = ""
        self.read_failed = False
        self.retry_after = 0
        return True

    def configure(self, flags, favorite, day):
        data = self.data | {k: flags[k] for k in FLAGS}
        data.update(favorite=favorite if data["remember"] else "", day=day if data["remember"] else "")
        if not data["continue_mood"]:
            data.update(mood="", stamp=0)
        if not data["diary"]:
            data["days"] = {}
        if not self.save(data):
            return False
        self.revision += 1
        return True

    def record(self, kind, mood, today=None):
        self.last_contact = time.monotonic()
        if kind not in KINDS or self.read_failed or self.last_contact < self.retry_after:
            return
        data = self.data.copy()
        if data["continue_mood"] and mood in MOODS:
            data.update(mood=mood, stamp=int(time.time()))
        if data["diary"]:
            key = (today or date.today()).isoformat()
            days = data["days"].copy()
            row = days.get(key, {}).copy()
            row[kind] = min(999999, row.get(kind, 0) + 1)
            days[key] = row
            data["days"] = {k: days[k] for k in sorted(days)[-30:]}
        if data != self.data:
            self.save(data)

    def restore(self, mood):
        age = time.time() - self.data["stamp"]
        if self.data["continue_mood"] and self.data["mood"] and 0 <= age < 1800:
            mood.current = self.data["mood"]
            mood.changed = mood.clock()
            mood.until = mood.changed + int(30000 * (1 - age / 1800))

    def invitation(self, wall, mood):
        if not self.data["invite"] or time.monotonic() - self.last_contact < 600:
            return None
        special = self.data["remember"] and self.data["day"] == wall.strftime("%m-%d")
        if special:
            return "今天是你记下的特别日子，一起庆祝一下吧！", "wave_both"
        favorite = self.data["favorite"] if self.data["remember"] else ""
        track = favorite or {"sleepy": "stretch_rub", "fond": "drink"}.get(mood, "wave_both")
        return {"wave_both": "在忙吗？有空来打个招呼吧。",
                "drink": "要和我一起喝点东西吗？",
                "stretch_rub": "要不要一起伸个懒腰？"}[track], track

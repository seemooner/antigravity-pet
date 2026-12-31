from datetime import date, datetime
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

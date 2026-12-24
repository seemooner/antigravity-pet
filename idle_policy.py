"""Choose at idle loop boundaries only. Never queue missed performances."""
from random import randint


ACTIVITY_RANGES = {
    "quiet": (5, 8),
    "standard": (2, 4),
    "lively": (1, 2),
}


class IdlePolicy:
    def __init__(self, choose=randint, activity="standard"):
        if activity not in ACTIVITY_RANGES:
            raise ValueError(f"Unsupported activity level: {activity}")
        self.choose = choose
        self.activity = activity
        self.last = None
        self.reset()

    def set_activity(self, activity):
        if activity not in ACTIVITY_RANGES:
            raise ValueError(f"Unsupported activity level: {activity}")
        if activity != self.activity:
            self.activity = activity
            self.reset()

    def reset(self):
        self.loop = 0
        lo, hi = ACTIVITY_RANGES[self.activity]
        self.due = self.choose(lo, hi)

    def sample(self, elapsed, duration, direction, tracks):
        loop = int(elapsed // duration)
        if loop <= self.loop:
            return None
        self.loop = loop
        if loop < self.due or elapsed % duration > 120:
            return None
        lo, hi = ACTIVITY_RANGES[self.activity]
        self.due = loop + self.choose(lo, hi)
        if self.activity == "quiet":
            options = ["blink", "blink", "ear_twitch"]
        elif self.activity == "lively":
            options = ["blink", "ear_twitch", "stretch", "yawn"]
        else:
            options = ["blink", "blink", "ear_twitch", "stretch"]
        if "stretch_rub" in tracks:
            options = ["stretch_rub" if action == "stretch" else action for action in options]
        if direction:
            options.append("gaze_" + direction)
        options = [name for name in options if name in tracks and name != self.last]
        if not options:
            return None
        self.last = options[self.choose(0, len(options)-1)]
        return self.last

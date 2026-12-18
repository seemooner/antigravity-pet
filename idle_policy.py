"""Choose at idle loop boundaries only. Never queue missed performances."""
from random import randint


class IdlePolicy:
    def __init__(self, choose=randint):
        self.choose = choose
        self.last = None
        self.reset()

    def reset(self):
        self.loop = 0
        self.due = self.choose(2, 4)

    def sample(self, elapsed, duration, direction, tracks):
        loop = int(elapsed // duration)
        if loop <= self.loop:
            return None
        self.loop = loop
        if loop < self.due or elapsed % duration > 120:
            return None
        self.due = loop + self.choose(2, 4)
        options = ["blink", "blink", "ear_twitch"]
        if direction:
            options.append("gaze_" + direction)
        options = [name for name in options if name in tracks and name != self.last]
        if not options:
            return None
        self.last = options[self.choose(0, len(options)-1)]
        return self.last

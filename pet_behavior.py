"""Local, session-only mood and attention rules. Times are monotonic ms."""
from dataclasses import dataclass
from math import exp
import re


_CHAT = (
    ("comfort", "pat", ("难过", "难受", "不开心", "不高兴", "不舒服", "心情不好", "好累", "累了",
                        "焦虑", "失眠", "烦死", "抱抱", "伤心", "想哭", "😢", "😭")),
    ("stretch", "stretch", ("伸懒腰", "伸个懒腰", "揉眼睛", "揉揉眼睛")),
    ("night", "yawn", ("晚安", "睡觉了", "去睡了", "好困", "困了", "good night", "🌙")),
    ("break", "pat", ("喝水", "喝饮料", "口渴", "喝奶茶", "喝一口")),
    ("praise", "shy", ("好可爱", "真可爱", "喜欢你", "爱你", "你好棒", "真漂亮", "好漂亮", "🥰")),
    ("cheer", "happy", ("成功了", "做到了", "太好了", "通过了", "好开心", "加油", "🎉")),
    ("question", "ear_twitch", ("?", "？", "为什么", "怎么做", "请问", "是什么")),
    ("hello", "wave", ("你好", "早安", "早上好", "晚上好", "我回来啦", "我回来了", "嗨", "👋")),
)


def chat_reaction(text, tracks=()):
    """Only classify the current user turn. Return internal IDs, never excerpts."""
    # Preserve invitations such as “要不要喝水”, then remove only the refused phrase.
    text = re.sub(r"(要|想|用)不\1", r"\1", text)
    text = re.sub(r"(?:不要|不想|不用|别|不)再?(?:伸个?懒腰|揉揉?眼睛|喝水|喝饮料|喝奶茶|喝一口)",
                  "", text)
    message = re.sub(r"(?:没有|没那么|并不|不再|不|没)(?:难过|难受|累了|困了|喜欢你|爱你|好可爱|好开心|想哭|焦虑|伤心)",
                     "", text.casefold())
    for cue, track, terms in _CHAT:
        if any(term in message for term in terms):
            if cue == "stretch" or (cue == "night" and "困" in message):
                if "stretch_rub" in tracks:
                    return "stretch", "stretch_rub"
                if cue == "stretch":
                    return cue, next((t for t in ("rub", "stretch") if t in tracks), "yawn")
            special = {"hello": "wave_both", "cheer": "wave_both", "break": "drink",
                       "night": "rub" if "困" in message else "desk"}.get(cue)
            return cue, special if special and special in tracks else track
    return None, "happy"


REGIONS = {"ears": "ear_twitch", "head": "pat", "body": "happy", "tail": "tail_glance"}
MOODS = {
    "calm": "平静", "happy": "开心", "shy": "害羞", "curious": "好奇",
    "sleepy": "困倦", "fond": "亲昵", "focused": "专注", "surprised": "惊讶",
}


# Head translation, roll (sine), tail translation in the rendered 320px canvas.
# Key poses at 0, 20, 40, 60, 80 and 100% of the existing actions.
_REST = (0, 0, 0, 0, 0)
_POSES = {
    "gaze_left": (_REST, (-2, 0, -.03, 0, 0), (-9, 1, -.23, 0, 0), (-9, 1, -.23, 0, 0), _REST, _REST),
    "gaze_right": (_REST, (1, 0, .03, 0, 0), (5, 0, .16, 0, 0), (5, 0, .16, 0, 0), _REST, _REST),
    "pat": (_REST, (-2, 10, 0, 0, 0), (-4, 18, 0, 0, 0), (-4, 18, 0, 0, 0), (-2, 10, 0, 0, 0), _REST),
    "shy": (_REST, (-7, 5, -.15, 0, 0), (-9, 10, -.25, 0, 0), (-9, 10, -.25, 0, 0), (-6, 5, -.15, 0, 0), _REST),
    "happy": (_REST, (0, -3, 0, 0, -4), (0, -12, 0, 0, -12), (0, -12, 0, 0, -12), (0, -6, 0, 0, -5), _REST),
    "tail_glance": (_REST, (-10, 0, 0, -2, -8), (-23, 6, -.15, -9, -19),
                    (-23, 6, -.15, -9, -19), (-10, 0, 0, -2, -8), _REST),
}


def pose(track, progress):
    if track == "stretch_rub":
        t = progress * 7.6
        def ramp(start, end):
            u = min(1., max(0., (t-start)/(end-start)))
            return u*u*(3-2*u)
        y = -4.34*ramp(.42,1.98)*(1-ramp(2.64,4.25)) + 3.86*ramp(3.34,4.33)*(1-ramp(6.44,7.25))
        return (0., y, 0., 0., y)
    if track == "desk":
        t = progress * 7.6
        def envelope(a, b, c, d):
            u = min(1., max(0., min((t-a)/(b-a), (d-t)/(d-c))))
            return u*u*(3-2*u)
        lean = envelope(1.14, 2.27, 5.52, 6.5)
        dy = 17.36*envelope(.16,1.45,6.14,7.43) + 27.48*lean
        return (-9*lean, dy, -.225*lean, 0., dy)
    if track in ("rub", "wave_both", "drink"):
        t = min(1., max(0., min(progress/.27, (1-progress)/.28)))
        y = {"rub": 4., "wave_both": -5., "drink": 1.}[track]*t*t*(3-2*t)
        return (0., y, 0., 0., y)
    keys = _POSES.get(track)
    if not keys:
        return _REST
    q = max(0., min(1., progress)) * (len(keys) - 1)
    i = min(int(q), len(keys) - 2)
    return tuple(a + (b - a) * (q - i) for a, b in zip(keys[i], keys[i+1]))


def tap_region(x, y, width, height, track="idle", progress=0.):
    if width <= 0 or height <= 0 or not (0 <= x < width and 0 <= y < height):
        return None
    x, y = x * 320 / width, y * 320 / height
    dx, dy, roll, tx, ty = pose(track, progress)
    # Invert head rotation around the eye line before testing tapered ears.
    c = (1 - roll * roll) ** .5
    u, v = x - 179 - dx, y - 97 - dy
    hx, hy = 179 + u*c + v*roll, 97 + v*c - u*roll
    if 26 <= hy <= 71:
        if (119 - .09*(hy-39) <= hx <= 126 + .95*(hy-34) and hy >= 34
                or 211 - .96*(hy-27) <= hx <= 216 + .16*(hy-28)):
            return "ears"
    if ((hx-174)/70)**2 + ((hy-83)/52)**2 <= 1 or (146 <= hx <= 195 and 19 <= hy < 46):
        return "head"
    u, v = x - tx, y - ty
    if ((u-72)/20)**2 + ((v-170)/22)**2 <= 1 or (
            167 <= v <= 217 and abs(u - (78 + .014*(v-172)**2)) <= 13):
        return "tail"
    return "body" if 42 <= x <= 279 and 40 <= y <= 310 else None


@dataclass
class Gaze:
    """Continuous pose on the inward half of the two original gaze clips."""
    started: int
    previous: int
    moved: int
    target: float = 0.
    position: float = 0.
    returning: bool = False

    def advance(self, now, dx, dy, width):
        dt = min(65, max(0, now - self.previous))
        self.previous = now
        if abs(dx) > 1.75*width or abs(dy) > width:
            self.returning = True
        target = min(1., max(0., (abs(dx)/width - .12) / .66))
        if dx < 0:
            target = -target
        if abs(target - self.target) > .045:
            self.moved, self.target = now, target
        if now - self.moved > 820 or now - self.started > 3350:
            self.returning = True
        goal = 0. if self.returning else self.target
        delta = (goal - self.position) * (1 - exp(-dt / 94))
        speed = dt / 260
        self.position += max(-speed, min(speed, delta))
        if self.returning and abs(self.position) < .025:
            return None
        return self.position


def tap_track(region, fallback, available):
    if fallback == "shy":
        return fallback
    preferred = REGIONS.get(region)
    return preferred if preferred in available else fallback


@dataclass
class Attention:
    candidate: str | None = None
    since: int = 0
    last: str | None = None
    next_at: int = 0

    def clear(self):
        self.candidate = self.last = None

    def sample(self, now, dx, dy, width, activity):
        # Hysteresis keeps small movements near the face from flickering.
        distance = abs(dx)
        if distance < width * .13 or distance > width * 1.75 or abs(dy) > width:
            self.clear()
            return None
        if distance < width * .24:
            self.candidate = None
            return None
        side = "left" if dx < 0 else "right"
        if self.candidate != side:
            self.candidate, self.since = side, now
            return None
        dwell, cooldown = {"quiet": (450, 4200), "standard": (180, 1550),
                           "lively": (110, 1250)}[activity]
        if side == self.last or now < self.next_at or now - self.since < dwell:
            return None
        self.last, self.next_at = side, now + cooldown
        return "gaze_" + side


class Mood:
    def __init__(self, clock):
        self.clock = clock
        self.reset()

    def reset(self):
        self.last_contact = self.clock()
        self.until = self.last_contact
        self.current = "calm"
        self.changed = self.last_contact
        self.flourish = None
        self.next_flourish = self.last_contact
        self.sleep_at = self.last_contact + 900_000
        self.sleep_index = 0
        self.drink_at = self.last_contact + 360_000
        self.stretch_at = self.last_contact
        self.yawn_at = self.last_contact

    def sample_idle(self, policy, elapsed, duration, tracks):
        """Give mood actions priority, then draw only eligible idle tracks."""
        action = self.idle_action(policy.activity, tracks)
        if action:
            return action
        now = self.clock()
        calm = self.read() == "calm"
        available = set(tracks)
        if not calm or now < self.yawn_at:
            available.discard("yawn")
        if "stretch_rub" in tracks and (not calm or now < self.stretch_at):
            available.difference_update(("stretch_rub", "stretch"))
        action = policy.sample(elapsed, duration, None, available)
        if action == "stretch_rub" and not self.try_stretch():
            return None
        if action == "yawn":
            self.yawn_at = now + 300_000
        return action

    def try_stretch(self):
        """A long idle stretch never counts as user contact or overrides an active mood."""
        now = self.clock()
        if now < self.stretch_at or self.read() != "calm":
            return False
        self.stretch_at = now + 300_000
        self.current, self.changed, self.until = "sleepy", now, now + 7600
        return True

    def read(self):
        now = self.clock()
        if now < self.until:
            return self.current
        return "sleepy" if now - self.last_contact >= 15 * 60_000 else "calm"

    def idle_action(self, activity, tracks):
        """One accent at an idle boundary. It never schedules its own timer."""
        now = self.clock()
        mood = self.read()
        if activity == "quiet":
            self.flourish = None
            return None
        if mood == "sleepy" and now >= self.sleep_at:
            first = "stretch_rub" if "stretch_rub" in tracks else "rub"
            choices = [name for name in (first, "desk", "yawn") if name in tracks]
            if not choices:
                return None
            for _ in choices:
                action = choices[self.sleep_index % len(choices)]
                self.sleep_index += 1
                if action == "stretch_rub" and now < self.stretch_at:
                    continue
                if action == "yawn" and now < self.yawn_at:
                    continue
                break
            else:
                return None
            self.sleep_at = now + 300_000
            self.changed = now
            if action == "stretch_rub":
                self.stretch_at = self.sleep_at
            elif action == "yawn":
                self.yawn_at = self.sleep_at
            return action
        if mood == "calm" and now >= self.drink_at and "drink" in tracks:
            self.drink_at = now + 360_000
            return "drink"
        if self.flourish and now >= self.next_flourish:
            owner, action = self.flourish
            self.flourish = None
            if action == "wave" and "wave_both" in tracks:
                action = "wave_both"
            if mood == owner and action in tracks:
                self.next_flourish = now + 24_000
                return action
        return None

    def respond(self, kind, track=None):
        now = self.clock()
        if kind == "gaze":
            if now < self.until:
                return
            mood, duration = "curious", 3500
        else:
            self.last_contact = now
            self.sleep_at = now + 900_000
            self.sleep_index = 0
            if track == "stretch_rub":
                self.stretch_at = now + 300_000
            if track == "yawn":
                self.yawn_at = now + 300_000
            if track == "drink":
                self.drink_at = now + 360_000
            self.flourish = None
            if kind == "lift":
                mood, duration = "surprised", 2300
            elif kind == "quota":
                mood, duration = "focused", 12_000
            elif track == "shy":
                mood, duration = "shy", 9000
            elif track in ("yawn", "rub", "stretch_rub", "desk"):
                mood, duration = "sleepy", 12_000
            elif track in ("pat", "drink"):
                mood, duration = "fond", 16_000
            elif kind == "peek" or track in ("ear_twitch", "tail_glance", "gaze_left", "gaze_right"):
                mood, duration = "curious", 6500
            else:
                mood, duration = "happy", 15_000
        if kind in ("tap", "chat"):
            accent = {"happy": "wave", "fond": "ear_twitch", "shy": "blink"}.get(mood)
            if accent == track or track in ("wave_both", "drink"):
                accent = None
            if accent:
                self.flourish = mood, accent
        self.changed = now
        self.current, self.until = mood, now + duration
        return mood

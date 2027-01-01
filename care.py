"""Local opt-in reminders. No window titles, input contents or interaction points."""
import ctypes
from dataclasses import replace
from datetime import datetime
from time import monotonic
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from action_state import Phase
from companion_personal import ReactionBubble

GREETINGS = {
    6: "早上好，今天也一起慢慢来。",
    11: "中午好，记得给自己留点午休时间。",
    18: "晚上好，忙完可以放松一下啦。",
    22: "夜深了，今天辛苦啦，早点休息吧。",
}
LINES = {"water": "喝口水，歇歇眼睛吧。", "move": "坐了一阵啦，起来活动一下吧。"}
INTERVALS = (30, 45, 60, 90)


def system_busy():
    """Respect Windows presentation, full-screen game and unavailable states."""
    if sys.platform != "win32":
        return False
    class Input(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("tick", ctypes.c_uint32)]
    info = Input(ctypes.sizeof(Input), 0)
    state = ctypes.c_int()
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return True
    idle = (ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xffffffff
    return (idle >= 180000 or ctypes.windll.shell32.SHQueryUserNotificationState(
        ctypes.byref(state)) != 0 or state.value != 5)


class CarePlan:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.last = clock()
        self.next_allowed = self.last + 60
        self.mute_until = 0
        self.active = 0
        self.next_kind = "water"
        self.greeted = ""
        self.blocked_since = None

    def reset_activity(self):
        self.last = self.clock()
        self.active = 0

    def poll(self, wall, options, blocked, busy=False):
        now = self.clock()
        delta, self.last = now - self.last, now
        if delta < 0 or delta > 90 or now < self.mute_until or wall.hour < 6 or wall.hour >= 23:
            self.active = 0
            return None
        if blocked:
            if self.blocked_since is None:
                self.blocked_since = now
            if now - self.blocked_since >= 900:
                self.active = 0
            return None
        if self.blocked_since is not None:
            self.blocked_since = None
            self.next_allowed = max(self.next_allowed, now + 60)
            delta = 0
        if options.care_minutes:
            self.active += delta
        if busy or now < self.next_allowed:
            return None
        slot = next((a for a,b in ((6,11),(11,14),(18,22),(22,23)) if a <= wall.hour < b), None)
        key = f"{wall.date()}-{slot:02d}" if slot is not None else ""
        if options.greetings and key > self.greeted:
            self.greeted = key
            self.next_allowed = now + 600
            return GREETINGS[slot]
        if options.care_minutes and self.active >= options.care_minutes * 60:
            self.active = 0
            self.next_allowed = now + 600
            kind = self.next_kind
            self.next_kind = "move" if kind == "water" else "water"
            return LINES[kind]
        return None


class Care:
    def __init__(self, controls):
        self.controls = controls
        self.plan = CarePlan()
        self.next_invite = monotonic() + 5400
        self.inviting = False
        self.plan.greeted = controls.preferences.store.value("care/lastGreeting", "", type=str)
        self.timer = QTimer(controls.pet)
        self.timer.setInterval(30000)
        self.timer.timeout.connect(self.poll)
        self.configure()

    def configure(self):
        opts = self.controls.preferences.options
        self.plan.reset_activity()
        enabled = self.controls.pet.book.data["invite"]
        if enabled and not self.inviting:
            self.next_invite = monotonic() + 5400
        self.inviting = enabled
        if opts.greetings or opts.care_minutes or enabled:
            self.timer.start()
        else:
            self.timer.stop()

    def _blocked(self):
        c = self.controls
        p = c.pet
        return (p.closing or not p.isVisible() or p.dock or c.preferences.options.activity == "quiet"
                or c.fullscreen_controller.yielded or c.focus_session.state.kind
                or system_busy() or c._fullscreen_probe(int(p.winId())))

    def _busy(self):
        c = self.controls
        p = c.pet
        # update() advances the animation clock. Only inspect the last phase here.
        return (QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None
                or getattr(getattr(p, "stars", None), "order", None)
                or p.gesture is not None or p.machine._phase != Phase.IDLE
                or (p.reaction_bubble and p.reaction_bubble.isVisible())
                or (p._quota_ui and p._quota_ui.detail.isVisible())
                or any(w is not None and w.isVisible() for w in
                       (c.chat, c.tokens, c.companion, c.book, c._settings, c.menu)))

    def can_nudge(self):
        return (6 <= datetime.now().hour < 23 and self.plan.clock() >= self.plan.mute_until
                and not self._blocked() and not self._busy())

    def poll(self):
        c = self.controls
        p = c.pet
        opts = c.preferences.options
        if self._blocked():
            self.plan.poll(datetime.now(), opts, True)
            return
        busy = self._busy()
        old = self.plan.greeted
        wall = datetime.now()
        text = self.plan.poll(wall, opts, False, busy)
        now = monotonic()
        if (not text and not busy and 6 <= wall.hour < 23 and not p.book.read_failed
                and now >= max(self.plan.mute_until, self.plan.next_allowed, self.next_invite)):
            invitation = p.book.invitation(wall, p.mood.read())
            if invitation:
                text, track = invitation
                self.next_invite = now + 5400
                self.plan.next_allowed = now + 600
                if track in p.pack.tracks:
                    p.ambient_id = p.start_interaction(track, manual=False)
                    if track == "stretch_rub":
                        p.mood.stretch_at = p.mood.clock() + 300000
        if old != self.plan.greeted:
            c.preferences.store.setValue("care/lastGreeting", self.plan.greeted)
            c.preferences.store.sync()
        if text:
            if p.reaction_bubble is None:
                p.reaction_bubble = ReactionBubble(p)
            owner = p.personal.names.owner
            p.reaction_bubble.present((owner + "，" if owner else "") + text, opts.theme)

    def save(self, **changes):
        prefs = self.controls.preferences
        if prefs.save(replace(prefs.options, **changes)):
            self.configure()

    def toggle_mute(self):
        now = self.plan.clock()
        self.plan.mute_until = 0 if now < self.plan.mute_until else now + 3600
        self.plan.reset_activity()

    def add_menu(self, root):
        from star_card_style import style_menu
        menu = style_menu(root.addMenu("作息与关怀"), self.controls.preferences.options.theme)
        opts = self.controls.preferences.options
        menu.addAction(("关闭" if opts.greetings else "开启") + "分时问候",
                       lambda: self.save(greetings=not opts.greetings))
        menu.addSeparator()
        menu.addAction("喝水与活动提醒").setEnabled(False)
        for m in (0, *INTERVALS):
            name = f"每 {m} 分钟" if m else "关闭提醒"
            menu.addAction(name + ("  · 当前" if m == opts.care_minutes else ""),
                           lambda checked=False, value=m: self.save(care_minutes=value))
        menu.addSeparator()
        muted = self.plan.clock() < self.plan.mute_until
        action = menu.addAction("恢复关怀提醒" if muted else "关怀静音 1 小时", self.toggle_mute)
        def refresh_mute():
            quiet = self.plan.clock() < self.plan.mute_until
            action.setText("恢复关怀提醒" if quiet else "关怀静音 1 小时")
        menu.aboutToShow.connect(refresh_mute)
        prefs = self.controls.preferences
        alerts = menu.addAction("额度不足与恢复提醒")
        alerts.setCheckable(True)
        alerts.setChecked(prefs.quota_alerts)

        def toggle_alerts(enabled):
            if not prefs.save_quota_alerts(enabled):
                alerts.setChecked(prefs.quota_alerts)

        alerts.triggered.connect(toggle_alerts)
        menu.addAction("23:00 至 06:00 自动静音").setEnabled(False)

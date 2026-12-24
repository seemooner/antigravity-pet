"""Opt-in, session-only countdown. No disk state, background thread or network."""
from math import ceil
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Qt

from action_state import Phase
from companion_personal import ReactionBubble
from star_card_style import menu_style


class Countdown:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.kind = None
        self.deadline = None
        self.held = 0
        self.completed = 0
        self.focus_minutes = 0
        self.duration = 0
        self.paired = False
        self.last = None

    def start(self, kind, minutes, paired=False):
        valid = {"专注": (15, 25, 45), "休息": (5,)}
        if self.kind or minutes not in valid.get(kind, ()) or (paired and kind != "专注"):
            return False
        self.kind = kind
        self.duration = minutes
        self.paired = paired
        self.deadline = self.clock() + minutes * 60
        self.last = None
        return True

    def remaining(self):
        return self.held if self.deadline is None else max(0, self.deadline - self.clock())

    def toggle(self):
        if not self.kind:
            return
        if self.deadline is None:
            self.deadline = self.clock() + self.held
            self.held = 0
        elif (left := self.remaining()) > 0:
            self.held = left
            self.deadline = None

    def cancel(self):
        self.deadline = self.kind = self.last = None
        self.held = 0
        self.duration = 0
        self.paired = False

    def finish(self):
        if self.deadline is None or self.remaining() > 0:
            return None
        kind = self.kind
        start_break = self.paired and self.clock() - self.deadline < 300
        if kind == "专注":
            self.completed += 1
            self.focus_minutes += self.duration
        self.cancel()
        if start_break:
            self.start("休息", 5)
        else:
            self.last = kind
        return kind

    def status(self):
        if not self.kind:
            return f"{self.last}已结束" if self.last else "尚未开始"
        minutes, seconds = divmod(ceil(self.remaining()), 60)
        prefix = "已暂停 · " if self.deadline is None else ""
        suffix = " · 含休息" if self.paired else ""
        return f"{prefix}{self.kind}  {minutes:02d}:{seconds:02d}{suffix}"


class FocusSession(QObject):
    def __init__(self, controls):
        super().__init__(controls.pet)
        self.controls = controls
        self.pet = controls.pet
        self.state = Countdown()
        self.alarm = QTimer(self)
        self.alarm.setSingleShot(True)
        self.alarm.setTimerType(Qt.PreciseTimer)
        self.alarm.timeout.connect(self.advance)

    def schedule(self):
        self.alarm.stop()
        if self.state.deadline is not None:
            self.alarm.start(max(1, ceil(self.state.remaining() * 1000)))
        if self.controls.tray:
            title = self.pet.windowTitle()
            hint = self.state.status() if self.state.last else ""
            if self.state.kind:
                hint = self.state.kind + ("中" if self.state.deadline is not None else "已暂停")
            self.controls.tray.setToolTip(title + (" · " + hint if hint else ""))

    def advance(self):
        deadline = self.state.deadline
        finished = self.state.finish()
        self.schedule()
        if finished and self.state.clock() - deadline < 300:
            self.notify(finished)

    def command(self, command, *args):
        if self.state.deadline is not None and self.state.remaining() == 0:
            if command == self.state.cancel:
                self.state.finish()
                self.state.cancel()
                self.schedule()
                return
            self.advance()
            return
        command(*args)
        self.schedule()

    def notify(self, kind):
        p = self.pet
        state = p.machine.update()
        if (p.closing or not p.isVisible() or p.dock or p.gesture is not None
                or p.idle_policy.activity == "quiet" or self.controls.fullscreen_controller.yielded
                or (state.phase != Phase.IDLE and state.animation_id != p.ambient_id)
                or (p._quota_ui and p._quota_ui.detail.isVisible())
                or (p.reaction_bubble and p.reaction_bubble.isVisible() and p.reaction_bubble.important)):
            return
        if kind == "专注":
            choices = ("stretch_rub", "stretch", "drink")
            text = ("专注结束，休息 5 分钟吧。" if self.state.kind == "休息"
                    else "这轮专注结束啦，起来活动一下吧。")
        else:
            choices = ("wave_both", "wave")
            text = "休息结束啦，准备好再继续吧。"
        track = next((t for t in choices if t in p.pack.tracks), None)
        if track:
            p.interrupt_ambient()
            p.ambient_id = p.start_interaction(track, manual=False)
            if track == "stretch_rub" and p.ambient_id is not None:
                p.mood.stretch_at = p.mood.clock() + 300_000
        if p.personal.names.bubbles:
            if p.reaction_bubble is None:
                p.reaction_bubble = ReactionBubble(p)
            owner = p.personal.names.owner
            p.reaction_bubble.present((owner + "，" if owner else "") + text,
                                      self.controls.preferences.options.theme, important=True)

    def add_menu(self, parent, theme):
        menu = parent.addMenu("专注陪伴")
        menu.setAttribute(Qt.WA_TranslucentBackground)
        menu.setWindowFlag(Qt.FramelessWindowHint)
        menu.setWindowFlag(Qt.NoDropShadowWindowHint)
        menu.setStyleSheet(menu_style(theme))
        status = menu.addAction("")
        status.setEnabled(False)
        count = menu.addAction("")
        count.setEnabled(False)
        menu.addSeparator()
        presets = []
        for kind, minutes in (("专注", 15), ("专注", 25), ("专注", 45), ("休息", 5)):
            presets.append(menu.addAction(f"{kind} {minutes} 分钟",
                lambda checked=False, k=kind, m=minutes: self.command(self.state.start, k, m)))
        presets.append(menu.addAction("专注 25 分钟 + 休息 5 分钟",
                                      lambda: self.command(self.state.start, "专注", 25, True)))
        pause = menu.addAction("暂停", lambda: self.command(self.state.toggle))
        cancel = menu.addAction("结束本轮", lambda: self.command(self.state.cancel))

        def refresh():
            if self.state.deadline is not None and self.state.remaining() == 0:
                self.advance()
            status.setText(self.state.status())
            count.setText(f"本次专注 {self.state.completed} 轮 · {self.state.focus_minutes} 分钟")
            active = bool(self.state.kind)
            for item in presets:
                item.setVisible(not active)
            pause.setVisible(active)
            pause.setText("继续" if self.state.deadline is None else "暂停")
            cancel.setVisible(active)

        tick = QTimer(menu)
        tick.setInterval(1000)
        tick.timeout.connect(refresh)
        menu.aboutToShow.connect(refresh)
        menu.aboutToShow.connect(lambda: tick.start())
        menu.aboutToHide.connect(tick.stop)
        refresh()

    def close(self):
        self.alarm.stop()
        self.state.cancel()

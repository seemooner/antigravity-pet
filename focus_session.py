"""Monotonic countdown and local focus history."""
from datetime import datetime
from math import ceil
from time import monotonic, time

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QSpinBox

from action_state import Phase
from companion_personal import ReactionBubble
from focus_store import FocusStore
from star_card_style import card_style, menu_style


class Countdown:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.kind = None
        self.deadline = None
        self.held = 0
        self.completed = 0
        self.focus_minutes = 0
        self.duration = 0
        self.break_minutes = 0
        self.last = None
        self.generation = 0

    @property
    def paired(self):
        return bool(self.break_minutes)

    def start(self, kind, minutes, paired=False, *, now=None):
        valid = {"专注": (15, 25, 45), "休息": (5,)}
        if (self.kind or type(kind) is not str or type(minutes) is not int
                or minutes not in valid.get(kind, ()) or type(paired) is not bool
                or (paired and kind != "专注")):
            return False
        return self._begin(kind, minutes, 5 if paired else 0, self.clock() if now is None else now)

    def start_custom(self, focus_minutes, break_minutes=0, *, now=None):
        if (self.kind or type(focus_minutes) is not int or not 5 <= focus_minutes <= 120
                or type(break_minutes) is not int or not 0 <= break_minutes <= 30):
            return False
        return self._begin("专注", focus_minutes, break_minutes, self.clock() if now is None else now)

    def _begin(self, kind, minutes, rest, now):
        self.generation += 1
        self.kind, self.duration, self.break_minutes = kind, minutes, rest
        self.deadline = now + minutes * 60
        self.last = None
        return True

    def remaining(self, now=None):
        if self.deadline is None:
            return self.held
        return max(0, self.deadline - (self.clock() if now is None else now))

    def toggle(self, now=None):
        if not self.kind:
            return
        now = self.clock() if now is None else now
        if self.deadline is None:
            self.deadline = now + self.held
            self.held = 0
        elif (left := self.remaining(now)) > 0:
            self.held = left
            self.deadline = None

    def cancel(self):
        self.deadline = self.kind = self.last = None
        self.held = self.duration = self.break_minutes = 0

    def settle(self, now, stop=False, wall=time):
        if self.deadline is None or now < self.deadline:
            return None
        late = now - self.deadline
        kind, minutes, rest = self.kind, self.duration, self.break_minutes
        timely = late < 300
        day = datetime.fromtimestamp(wall() - late).date() if timely and kind == "专注" else None
        if day:
            self.completed += 1
            self.focus_minutes += minutes
        self.cancel()
        if not stop:
            if rest and timely:
                self._begin("休息", rest, 0, now)
            else:
                self.last = kind
        return kind, timely, day, minutes

    def finish(self):
        result = self.settle(self.clock())
        return result[0] if result else None

    def status(self):
        if not self.kind:
            return f"{self.last}已结束" if self.last else "尚未开始"
        minutes, seconds = divmod(ceil(self.remaining()), 60)
        prefix = "已暂停 · " if self.deadline is None else ""
        suffix = " · 含休息" if self.paired else ""
        return f"{prefix}{self.kind}  {minutes:02d}:{seconds:02d}{suffix}"


class FocusCustomDialog(QDialog):
    def __init__(self, parent, theme):
        super().__init__(parent)
        self.setWindowTitle("自定义时长")
        self.setStyleSheet(card_style(theme))
        form = QFormLayout(self)
        self.focus = QSpinBox()
        self.rest = QSpinBox()
        for label, field, low, high, value in (("专注", self.focus, 5, 120, 25),
                                                ("休息", self.rest, 0, 30, 0)):
            field.setRange(low, high)
            field.setValue(value)
            field.setSuffix(" 分钟")
            field.setAccessibleName(label)
            form.addRow(label, field)
        self.rest.setSpecialValueText("不休息")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("开始")
        buttons.button(QDialogButtonBox.Ok).setDefault(True)
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.focus.selectAll()


class FocusSession(QObject):
    def __init__(self, controls):
        super().__init__(controls.pet)
        self.controls = controls
        self.pet = controls.pet
        self.state = Countdown()
        self.wall = time
        self.celebrated_day = None
        self.store = FocusStore(getattr(getattr(self.pet, "companion", None), "path", None))
        self.custom = None
        self.closed = False
        self.capsule = None
        self.alarm = QTimer(self)
        self.alarm.setSingleShot(True)
        self.alarm.setTimerType(Qt.PreciseTimer)
        self.alarm.timeout.connect(self.advance)

    def schedule(self, now=None):
        self.alarm.stop()
        if self.state.deadline is not None:
            self.alarm.start(max(1, ceil(self.state.remaining(now) * 1000)))
        if self.controls.tray:
            title = self.pet.windowTitle()
            hint = self.state.status() if self.state.last else ""
            if self.state.kind:
                hint = self.state.kind + ("中" if self.state.deadline is not None else "已暂停")
            self.controls.tray.setToolTip(title + (" · " + hint if hint else ""))

        self.sync()
        if hasattr(self.pet, "wake") and not self.closed:
            self.pet.wake()

    def sync(self):
        if self.closed:
            return
        if self.custom:
            self.custom.setStyleSheet(card_style(self.controls.preferences.options.theme))
        if self.state.kind and self.capsule is None:
            from focus_capsule import FocusCapsule
            self.capsule = FocusCapsule(self)
        if self.capsule:
            self.capsule.sync()

    def advance(self):
        self.command(None)

    def command(self, command, *args, generation=None):
        state = self.state
        if self.closed or (generation is not None and generation != state.generation):
            return
        now = state.clock()
        stop = command == state.cancel
        result = state.settle(now, stop, self.wall)
        if result:
            kind, timely, day, minutes = result
            reached = False
            if day:
                self.store.record(day, minutes)
                if not stop and not self.store.read_failed and not self.store.write_failed:
                    goal = getattr(self.controls.preferences, "focus_goal", 0)
                    if goal > 0 and day == self.store.today() and self.celebrated_day != day:
                        after = self.store.data["daily"].get(day.isoformat(), {}).get("minutes", 0)
                        if after - minutes < goal <= after:
                            self.celebrated_day = day
                            reached = True
                overview = getattr(self.controls, "companion", None)
                if overview and overview.isVisible():
                    overview.refresh_focus()
            self.schedule(now)
            if timely and not stop:
                if reached:
                    self.notify(kind, goal_reached=True)
                else:
                    self.notify(kind)
                self.sync()
        elif command is not None:
            if command == state.toggle:
                state.toggle(now)
            elif command in (state.start, state.start_custom):
                command(*args, now=now)
            else:
                command(*args)
            self.schedule(now)
        elif not self.alarm.isActive() and state.deadline is not None:
            self.schedule(now)

    def configure(self):
        if self.closed or self.state.kind or self.custom:
            return
        dialog = self.custom = FocusCustomDialog(self.pet, self.controls.preferences.options.theme)
        try:
            if dialog.exec() == QDialog.Accepted:
                self.command(self.state.start_custom, dialog.focus.value(), dialog.rest.value())
        finally:
            self.custom = None
            dialog.deleteLater()

    def notify(self, kind, goal_reached=False):
        p = self.pet
        state = p.machine.update()
        fullscreen = getattr(self.controls, "fullscreen_controller", None)
        if (p.closing or not p.isVisible() or p.dock or p.gesture is not None
                or p.idle_policy.activity == "quiet" or getattr(fullscreen, "yielded", False)
                or (state.phase != Phase.IDLE and state.animation_id != p.ambient_id)
                or (p._quota_ui and p._quota_ui.detail.isVisible())
                or (p.reaction_bubble and p.reaction_bubble.isVisible() and p.reaction_bubble.important)):
            return
        if kind == "专注":
            choices = ("stretch_rub", "stretch", "drink")
            text = (f"专注结束，休息 {self.state.duration} 分钟吧。" if self.state.kind == "休息"
                    else "这轮专注结束啦，起来活动一下吧。")
            care = getattr(self.controls, "care", None)
            if (goal_reached and 6 <= datetime.fromtimestamp(self.wall()).hour < 23
                    and (not care or care.plan.clock() >= care.plan.mute_until)):
                text += " 今日目标达成啦！"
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
        today = menu.addAction("")
        today.setEnabled(False)
        count = menu.addAction("")
        count.setEnabled(False)
        menu.addSeparator()
        presets = []
        for kind, minutes in (("专注", 15), ("专注", 25), ("专注", 45), ("休息", 5)):
            presets.append(menu.addAction(f"{kind} {minutes} 分钟",
                lambda checked=False, k=kind, m=minutes: self.command(self.state.start, k, m)))
        presets.append(menu.addAction("专注 25 分钟 + 休息 5 分钟",
                                      lambda: self.command(self.state.start, "专注", 25, True)))
        presets.append(menu.addAction("自定义时长…", self.configure))
        pause = menu.addAction("暂停")
        cancel = menu.addAction("结束本轮")
        for action, command in ((pause, self.state.toggle), (cancel, self.state.cancel)):
            action.triggered.connect(lambda checked=False, a=action, c=command:
                                     self.command(c, generation=a.data()))

        def refresh():
            self.advance()
            # A press begun on the focus menu must not finish a newly started break.
            if menu.isVisible() and pause.data() != self.state.generation:
                menu.close()
                return
            today.setText(self.store.summary()[0])
            for action in (pause, cancel):
                action.setData(self.state.generation)
            status.setText(self.state.status())
            count.setText(f"本次 {self.state.completed} 轮 · {self.state.focus_minutes} 分钟")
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
        if self.closed:
            return
        self.closed = True
        if self.capsule:
            self.capsule.shutdown()
            self.capsule = None
        if self.custom:
            self.custom.reject()
        self.alarm.stop()
        self.state.cancel()

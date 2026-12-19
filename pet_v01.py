"""Antigravity desktop pet."""
import argparse
import json
from pathlib import Path
import sys
import time

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from action_state import Action, ActionMachine, Phase
from diagnostics import TITLE, VERSION, journal
from desktop_controls import DesktopControls
from dock_playback import DockPlayback, SIDES, SLIDE_MS, supports_docking
from drag_position import clamp_origin, physical_point, shared_sides
from edge_dock import DockPhase, EdgeDockPolicy, PlaybackIntent
from frame_clock import next_delay
from idle_policy import IdlePolicy
from PySide6.QtGui import QCursor
from gesture_policy import GesturePolicy
from motion import FrameBuffer, MotionPack
from pet_preferences import Preferences
from quota_client import QuotaClient
from star_card_style import menu_style
from transitions import PoseEntries

TRACKS = {
    Action.IDLE: "idle", Action.INTERACTION: "idle", Action.STAR_DIAL: "quota",
    Action.LIFT: "lift", Action.HOVER: "hold", Action.LAND: "land",
}
LOOPS = {"idle", "hold"}
# In the current landing art, frame 20 ends the initial descent.
LAND_DESCENT_FRAMES = 20
DOCK_TRIGGER_PX = 16
INTERACTIONS = {
    "blink": "眨眼", "ear_twitch": "抖耳", "wave": "招手", "pat": "摸头",
    "happy": "开心", "shy": "害羞", "tail_glance": "回头看尾巴",
    "stretch": "伸懒腰", "yawn": "打哈欠", "gaze_left": "看左侧", "gaze_right": "看右侧",
}


class Pet(QWidget):
    def __init__(self, pack, trace=None, entries=None, *, live_quota=False, history_path=None,
                 preferences=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Window | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(TITLE)
        self.setFixedSize(256, 256)
        self.setFocusPolicy(Qt.StrongFocus)
        self.pack = pack
        self.trace = trace
        self.paint_samples = None
        self.preferences = preferences
        self.controls = None
        self.buffer = FrameBuffer(pack)
        self.gesture = None
        self.grab_point = QPoint()
        self.origin = QPoint()
        self.drag_screen = None
        self.drop_target = None
        self.dock = None
        self.dock_screen = None
        self.dock_phase = None
        self.slide = 0.0
        self.manual = None
        self.ambient_id = None
        self.idle_policy = IdlePolicy()
        self.ambient_enabled = True
        self.hold_armed_pose = False
        self.dock_sides = tuple(side for side in SIDES if supports_docking(pack.tracks, (side,)))
        self.edge_policy = EdgeDockPolicy(pack.tracks, clock=self.now_ms)
        self.gesture_policy = GesturePolicy(clock=self.now_ms)
        self.quota_client = QuotaClient(self, history_path=history_path) if live_quota else None
        self.has_quota = bool(self.dock_sides or live_quota)
        self._quota_ui = None
        if live_quota:
            self.quota_client.changed.connect(self.note_quota_state)
            if not preferences or preferences.options.refresh_minutes:
                QTimer.singleShot(0, self, self.quota_client.refresh)
        if self.dock_sides:
            QApplication.instance().screenRemoved.connect(self.remove_screen)
        self.frame = None
        self.presented = None
        self.composite = None
        self.source_surface = None
        self.entry_map = entries
        self.entry = None
        self.source_frame = None
        self.mix = 1.0
        self.first_entry_ready = False
        self.changed = 0
        self.action = None
        self.track_started = time.perf_counter()
        self.machine = ActionMachine(drag_threshold=QApplication.startDragDistance(), clock=self.now_ms,
                                     lift_ms=pack.tracks["lift"].ends[-1],
                                     land_ms=pack.tracks["land"].ends[-1])
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.update_frame)
        self.timer.setSingleShot(True)
        self.closing = False
        self.sync_action()
        self.buffer.get(0)  # Decode the first pose while the tray is being prepared.
        if preferences:
            self.controls = DesktopControls(self, preferences)
            self.controls.start()

    @property
    def quota_ui(self):
        if self.has_quota and self._quota_ui is None:
            from dock_quota import DockQuota
            panel = DockQuota(self, self.quota_client)
            panel.badge.installEventFilter(self)
            panel.detail.installEventFilter(self)
            if self.preferences:
                panel.set_theme(self.preferences.options.theme)
            self._quota_ui = panel
        return self._quota_ui

    def note(self, event, **fields):
        if event == "quota_read":
            journal.emit(event, **fields)
        if self.trace:
            with self.trace.open("a", encoding="utf8") as stream:
                print(json.dumps(dict(event=event, action=self.action,
                                      monotonic_ns=time.perf_counter_ns(), **fields)), file=stream)

    def note_quota_state(self):
        client = self.quota_client
        if not client.busy:
            self.note("quota_read", status=client.state.status, version=client.version,
                      group_count=len(client.state.groups), history_count=len(client.history),
                      **client.diagnostic)

    @staticmethod
    def now_ms():
        return time.perf_counter_ns() // 1_000_000

    def sync_action(self, dock_frame=None):
        state = self.machine.update()
        track = dock_frame.track if dock_frame else TRACKS[state.action]
        if not dock_frame and state.action == Action.INTERACTION and self.manual:
            manual_id, manual_track = self.manual
            if state.animation_id == manual_id:
                track = manual_track
        if track != self.action:
            previous = self.presented[:2] if self.presented else None
            self.entry = self.entry_map.find(previous, track) if self.entry_map else None
            self.source_frame = self.presented if self.entry else None
            self.source_surface = self.composite if self.entry else None
            self.first_entry_ready = False
            self.mix = 0.0 if self.entry else 1.0
            if track == "idle":
                self.idle_policy.reset()
            self.action = track
            self.track_started = time.perf_counter()
            self.buffer.select(track)
            self.wake()
            self.note("action", animation_id=state.animation_id,
                      land_from=state.land_from_lift_progress,
                      previous_frame=previous,
                      entry_frame=self.entry.frame if self.entry else None)
        return state

    def wake(self):
        if not self.closing and self.isVisible():
            self.timer.start(0)

    def set_pet_size(self, size):
        if size not in (256, 320) or (self.width(), self.height()) == (size, size):
            return
        old_center = self.geometry().center()
        self.composite = None
        self.setFixedSize(size, size)
        if self.dock and self.dock_screen:
            area = self.dock_screen.availableGeometry()
            x = area.left() if self.dock.side == "left" else area.right() - size + 1
            y = max(area.top(), min(self.y(), area.bottom() - size + 1))
            self.move(x, y)
            if self._quota_ui and self._quota_ui.badge.isVisible():
                self._quota_ui.anchor()
        else:
            screen = self.screen() or QApplication.primaryScreen()
            area = screen.availableGeometry()
            x = max(area.left(), min(old_center.x() - size // 2, area.right() - size + 1))
            y = max(area.top(), min(old_center.y() - size // 2, area.bottom() - size + 1))
            self.move(x, y)
        if self._quota_ui and self._quota_ui.detail.isVisible():
            self._quota_ui.position_detail()
        self.update()

    def showEvent(self, event):
        if self.action == "idle":
            self.track_started = time.perf_counter()
        super().showEvent(event)
        self.wake()

    def interrupt_ambient(self):
        if self.ambient_id is not None:
            self.machine.finish_playback(self.ambient_id)
            self.ambient_id = None

    def hideEvent(self, event):
        self.interrupt_ambient()
        self.idle_policy.reset()
        self.timer.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if self.dock and event.type() in (QEvent.Enter, QEvent.Leave, QEvent.Show, QEvent.Hide):
            self.wake()
        return super().eventFilter(watched, event)

    def schedule(self, delay):
        deadline = self.machine.deadline_ms
        if deadline is not None:
            left = max(1, deadline - self.now_ms())
            delay = left if delay is None else min(left, delay)
        if delay is None:
            self.timer.stop()
        else:
            self.timer.start(max(1, delay))

    def update_frame(self):
        if self.closing or not self.isVisible():
            return
        state = self.machine.update()
        if (self.ambient_enabled and state.phase == Phase.IDLE and self.action == "idle" and not self.dock
                and not self.drop_target and self.gesture is None):
            elapsed = (time.perf_counter() - self.track_started) * 1000
            duration = self.pack.tracks["idle"].ends[-1]
            if elapsed >= (self.idle_policy.loop + 1) * duration:
                dx = QCursor.pos().x() - self.geometry().center().x()
                direction = "left" if dx < -80 else "right" if dx > 80 else None
                track = self.idle_policy.sample(elapsed, duration, direction, self.pack.tracks)
                if track and not (self._quota_ui and self._quota_ui.detail.isVisible()):
                    self.start_interaction(track)
                    self.ambient_id = self.machine.update().animation_id
                    self.note("ambient", track=track)
        if state.action in (Action.LIFT, Action.HOVER):
            self.gesture_policy.cancel_feedback()
        if self.dock and state.action in (Action.LIFT, Action.HOVER):
            self.move_toward(self.grab_point)
        if self.hold_armed_pose and state.phase == Phase.ARMED:
            self.schedule(None)
            return
        self.hold_armed_pose = False
        if self.drop_target and self.gesture is None and state.action == Action.IDLE:
            side, screen = self.drop_target
            self.drop_target = None
            if screen in QApplication.screens():
                self.start_dock(side, screen)
        dock_frame = self.update_dock() if self.dock else None
        if dock_frame and dock_frame.phase != self.dock_phase:
            self.dock_phase = dock_frame.phase
            self.note("dock_phase", side=self.dock.side, phase=self.dock_phase, index=dock_frame.index)
            if self.dock_phase == "rest":
                self.quota_ui.anchor()
        slide = dock_frame.slide if dock_frame else 0.0
        slide_changed = self.slide != slide
        self.slide = slide
        state = self.sync_action(dock_frame)
        action = self.action
        track = self.pack.tracks[action]
        amount = 1.0
        start = 0
        if dock_frame:
            index = dock_frame.index
            if dock_frame.phase == "rest":
                due = self.edge_policy.due_at_ms
                delay = None if due is None or self.gesture is not None else due - self.now_ms()
            elif dock_frame.phase == "slide":
                delay = min(16, self.dock.started + SLIDE_MS - self.now_ms())
            else:
                origin = (self.dock.started + SLIDE_MS if dock_frame.phase == "enter"
                          else self.dock.peek_started)
                delay = next_delay(track.ends, index, self.now_ms() - origin)
        elif self.entry:
            selected = self.entry.frame
            start = track.ends[selected - 1] if selected else 0
            elapsed, amount = self.entry.sample(state.progress, track.ends[-1], start)
            if not self.first_entry_ready:
                elapsed, amount = start, 0.0
        elif action in LOOPS:
            elapsed = (time.perf_counter() - self.track_started) * 1000
        else:
            start = 0
            if action == "land":
                descent = track.ends[min(len(track.ends), LAND_DESCENT_FRAMES) - 1]
                lift = state.land_from_lift_progress
                start = (1 - lift) * descent
            elapsed = start + state.progress * (track.ends[-1] - start)
        if not dock_frame:
            index = track.frame_at(elapsed, action in LOOPS)
            if amount < 1:
                delay = 8
            else:
                delay = next_delay(track.ends, index, elapsed, loop=action in LOOPS,
                                   start=start, blend_ms=self.entry.blend_ms if self.entry else 0)
        self.schedule(delay)
        if self.frame and self.frame[:2] == (action, index):
            if amount != self.mix or slide_changed:
                self.mix = amount
                self.update()
            return
        pixels = self.buffer.get(index)
        if pixels is None:
            self.schedule(2)
            return
        _, _, x, y, w, h, _ = track.frames[index]
        image = QImage(pixels, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied) if pixels else QImage()
        first = not self.frame or self.frame[0] != action
        self.frame = (action, index, image, pixels, (x, y, w, h))
        self.first_entry_ready = True
        self.mix = amount
        self.changed += 1
        if self.trace and (first or index == 0 or (self.changed % 12 == 0)):
            self.note("frame", index=index, bridge_mix=round(amount, 3))
        self.update()

    def image_rect(self, frame):
        action, _, _, _, (x, y, w, h) = frame
        track = self.pack.tracks[action]
        side = self.width() * track.scale
        scale = side / self.pack.size
        dx = (self.width() - side) / 2 + self.width() * track.offset[0]
        dy = self.height() - side + self.height() * track.offset[1]
        return QRectF(dx + x * scale, dy + y * scale, w * scale, h * scale)

    def bridge_image(self, target):
        dpr = self.devicePixelRatioF()
        size = QSize(round(self.width() * dpr), round(self.height() * dpr))
        surface = QImage(size, QImage.Format_ARGB32_Premultiplied)
        surface.setDevicePixelRatio(dpr)
        surface.fill(Qt.transparent)
        painter = QPainter(surface)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        amount = self.mix
        dx = self.entry.dx * self.width()
        dy = self.entry.dy * self.height()
        painter.setOpacity(1 - amount)
        if self.source_surface is not None:
            old = QRectF(self.rect()).translated(dx * amount, dy * amount)
            painter.drawImage(old, self.source_surface)
        else:
            old = self.image_rect(self.source_frame).translated(dx * amount, dy * amount)
            painter.drawImage(old, self.source_frame[2])
        painter.setCompositionMode(QPainter.CompositionMode_Plus)
        painter.setOpacity(amount)
        painter.drawImage(target.translated(-dx * (1-amount), -dy * (1-amount)), self.frame[2])
        painter.end()
        return surface

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.frame and not self.frame[2].isNull():
            if self.frame[0] != self.action and self.composite is not None:
                painter.drawImage(QRectF(self.rect()), self.composite)
            else:
                target = self.image_rect(self.frame)
                if self.dock and self.frame[0] == "idle" and self.dock_phase in ("slide", "enter"):
                    direction = -1 if self.dock.side == "left" else 1
                    shift = 1.0 if self.dock_phase == "enter" else self.slide
                    target.translate(direction * self.width() * shift, 0)
                if self.source_frame and self.entry and self.mix < 1.0 and self.frame[0] == self.action:
                    self.composite = self.bridge_image(target)
                    painter.drawImage(QRectF(self.rect()), self.composite)
                else:
                    self.composite = None
                    painter.drawImage(target, self.frame[2])
                self.presented = self.frame
        painter.end()
        if self.paint_samples is not None and self.presented and self.presented[0] == "quota":
            self.paint_samples.append(time.perf_counter_ns())
        if self.presented and getattr(self, "startup_report", None):
            path, self.startup_report = self.startup_report, None

            def ready():
                path.write_text(json.dumps({"ready_ns": time.perf_counter_ns(), "version": VERSION,
                                             "track": self.presented[0]}), "utf8")
                self.close()

            QTimer.singleShot(0, self, ready)

    def start_quota(self):
        self.interrupt_ambient()
        if self.dock:
            self.quota_ui.open()
            return
        track = self.gesture_policy.request_star_dial(self.machine.update(), self.pack.tracks,
                                                     manual=True)
        if track == "quota" and self.machine.play_star_dial(self.pack.tracks[track].ends[-1]) is not None:
            self.sync_action()

    def start_interaction(self, track):
        self.interrupt_ambient()
        if self.dock or track not in self.pack.tracks:
            return
        action_id = self.machine.play_interaction(self.pack.tracks[track].ends[-1])
        if action_id is not None:
            self.manual = action_id, track
            self.sync_action()

    def start_dock(self, side, screen=None):
        self.interrupt_ambient()
        if (side not in self.dock_sides or self.dock or self.gesture is not None
                or self.machine.update().action != Action.IDLE):
            return
        screen = screen or self.screen()
        area = screen.availableGeometry()
        x = area.left() if side == "left" else area.right() - self.width() + 1
        y = max(area.top(), min(self.y(), area.bottom() - self.height() + 1))
        self.dock = DockPlayback(side, self.now_ms())
        self.dock_screen = screen
        screen.geometryChanged.connect(self.dock_geometry_changed)
        screen.availableGeometryChanged.connect(self.dock_geometry_changed)
        self.edge_policy.dock(side)
        self.wake()
        self.move(x, y)

    def update_dock(self):
        now = self.now_ms()
        frame = self.dock.sample(self.pack.tracks, now)
        policy = self.edge_policy
        random_paused = self.preferences is not None and not self.preferences.options.random_peek
        policy.set_quota_active(random_paused or self.quota_ui.badge.underMouse()
                                or self.quota_ui.detail.isVisible())
        # The calibrated source clock owns all frames, including the seam into retract.
        if policy.phase == DockPhase.ENTER and frame.phase == "rest":
            policy.playback_finished(policy.current.sequence)
        if policy.phase == DockPhase.PEEK and frame.phase in ("return", "rest"):
            policy.playback_finished(policy.current.sequence)
        if policy.phase == DockPhase.RETRACT and frame.phase == "rest":
            policy.playback_finished(policy.current.sequence)
        if self.gesture is None:
            due = policy.due_at_ms
            request = policy.update()
            if request:
                now = self.now_ms()
                self.play_dock_peek(request, now, due)
                frame = self.dock.sample(self.pack.tracks, now)
        return frame

    def play_dock_peek(self, request, now, due=None):
        if request.intent == PlaybackIntent.PEEK_OUT and self.dock.request_peek(self.pack.tracks, now):
            self.wake()
            self.note("dock_peek", side=request.side, sequence=request.sequence,
                      trigger="manual" if due is None else "random", due_ms=due, now_ms=now)

    def request_peek(self):
        if self.dock and self.gesture is None and not self.quota_ui.detail.isVisible():
            request = self.edge_policy.request_peek()
            if request:
                self.play_dock_peek(request, self.now_ms())

    def dock_geometry_changed(self, *_):
        self.edge_policy.geometry_changed()
        self.clear_dock()

    def clear_dock(self):
        if self.dock:
            self.edge_policy.cancel()
            self.dock_screen.geometryChanged.disconnect(self.dock_geometry_changed)
            self.dock_screen.availableGeometryChanged.disconnect(self.dock_geometry_changed)
            self.quota_ui.hide()
            self.dock = self.dock_screen = self.dock_phase = None
            self.wake()
            self.slide = 0.0

    def remove_screen(self, screen):
        if screen == self.dock_screen:
            self.clear_dock()
        if screen == self.drag_screen:
            self.drag_screen = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.start_quota()
        elif event.key() in (Qt.Key_L, Qt.Key_R):
            self.start_dock("left" if event.key() == Qt.Key_L else "right")
        elif event.key() == Qt.Key_P:
            self.request_peek()
        elif event.key() == Qt.Key_Q and self.quota_ui:
            self.quota_ui.open()
        elif event.key() == Qt.Key_S and self.controls:
            self.controls.settings.open_current()
        elif event.key() == Qt.Key_U and self.dock:
            self.clear_dock()
            self.sync_action()
        elif event.key() == Qt.Key_Escape:
            journal.emit("exit_request", source="escape")
            self.close()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        self.populate_menu(menu)
        menu.exec(event.globalPos())

    def populate_menu(self, menu, from_tray=False):
        theme = self.preferences.options.theme if self.preferences else "dark"
        menu.setAttribute(Qt.WA_TranslucentBackground)
        menu.setWindowFlag(Qt.FramelessWindowHint)
        menu.setWindowFlag(Qt.NoDropShadowWindowHint)
        menu.setStyleSheet(menu_style(theme))

        def add_group(builders):
            non_empty = [b for b in builders if b is not None]
            if not non_empty:
                return
            if menu.actions():
                menu.addSeparator()
            for build in non_empty:
                build()

        # Group 1: Quota & stats
        quota_items = []
        if self.has_quota:
            show_quota = self.controls.view_quota if from_tray else lambda: self.quota_ui.open()
            quota_items.append(lambda: menu.addAction("查看额度", show_quota))
        if self.controls:
            quota_items.append(lambda: menu.addAction("Token 统计", self.controls.open_tokens))
        if not self.dock and self.isVisible():
            quota_items.append(lambda: menu.addAction("查阅星盘", self.start_quota))
        add_group(quota_items)

        # Group 2: Character actions & edge docking
        motion_items = []
        if self.dock_sides:
            if self.dock:
                motion_items.append(lambda: menu.addAction("探头", self.request_peek))
                motion_items.append(lambda: menu.addAction("离开屏幕边缘", self.clear_dock))
            elif self.isVisible():
                def add_actions_submenu():
                    actions = menu.addMenu("手动动作")
                    actions.setAttribute(Qt.WA_TranslucentBackground)
                    actions.setWindowFlag(Qt.FramelessWindowHint)
                    actions.setWindowFlag(Qt.NoDropShadowWindowHint)
                    actions.setStyleSheet(menu_style(theme))
                    for track, label in INTERACTIONS.items():
                        if track in self.pack.tracks:
                            actions.addAction(
                                label,
                                lambda checked=False, name=track: self.start_interaction(name),
                            )

                motion_items.append(add_actions_submenu)
                if "left" in self.dock_sides:
                    motion_items.append(lambda: menu.addAction("停靠左侧", lambda: self.start_dock("left")))
                if "right" in self.dock_sides:
                    motion_items.append(lambda: menu.addAction("停靠右侧", lambda: self.start_dock("right")))
        add_group(motion_items)

        # Group 3: Chat & settings
        app_items = []
        if self.controls:
            app_items.append(lambda: menu.addAction("猫娘闲聊", self.controls.open_chat))
            app_items.append(lambda: menu.addAction("桌宠设置", lambda: self.controls.settings.open_current()))
        add_group(app_items)

        # Group 4: Window & exit
        window_items = []
        if self.controls and self.controls.tray:
            window_items.append(lambda: menu.addAction("找回桌宠", self.controls.find_pet))
            window_items.append(lambda: menu.addAction(
                "隐藏桌宠" if self.isVisible() else "显示桌宠",
                self.controls.toggle_visibility,
            ))

        def request_exit():
            journal.emit("exit_request", source="tray" if from_tray else "menu")
            self.close()

        window_items.append(lambda: menu.addAction("退出桌宠", request_exit))
        add_group(window_items)

    @staticmethod
    def point_fields(point):
        return point.x(), point.y()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        position = event.globalPosition().toPoint()
        was_interaction = self.machine.update().action == Action.INTERACTION
        gesture = self.machine.press(self.point_fields(position))
        if gesture is None:
            return
        self.drop_target = None
        self.gesture = gesture
        self.wake()
        self.grab_point = position
        self.origin = self.pos()
        self.drag_screen = QApplication.screenAt(position) or self.screen()
        self.setFocus()
        self.note("press", x=position.x(), y=position.y(), gesture=gesture)
        self.hold_armed_pose = bool(was_interaction and self.presented
                                    and self.presented[0] in INTERACTIONS)
        if not self.dock and not self.hold_armed_pose:
            self.sync_action()
        event.accept()

    def move_toward(self, cursor):
        self.leave_dock_for_drag()
        screen = QApplication.screenAt(cursor) or self.drag_screen or self.screen()
        area = screen.availableGeometry()
        target = self.origin + cursor - self.grab_point
        shared = self.shared_edges(screen, cursor)
        work = area.left(), area.top(), area.right() + 1, area.bottom() + 1
        xy = clamp_origin(target.x(), target.y(), self.width(), self.height(), work, shared)
        if sys.platform == "win32" and shared:
            import ctypes
            nx, ny = physical_point(self.screen_spec(screen), xy)
            # A top-left corner in Qt's logical gap cannot be placed via QWidget.move.
            # Keep the native window size, activation and z-order under Qt control.
            if not ctypes.windll.user32.SetWindowPos(int(self.winId()), 0, nx, ny, 0, 0, 0x15):
                self.move(*xy)
        else:
            self.move(*xy)
        self.drag_screen = screen
        self.note("move", x=self.x(), y=self.y(), gesture=self.gesture, screen=screen.name(),
                  cursor=[cursor.x(), cursor.y()])

    @staticmethod
    def screen_spec(screen):
        return (*screen.geometry().getRect(), screen.devicePixelRatio())

    @classmethod
    def shared_edges(cls, screen, cursor):
        if sys.platform == "win32":
            return shared_sides(cls.screen_spec(screen),
                                [cls.screen_spec(s) for s in QApplication.screens()],
                                (cursor.x(), cursor.y()))
        bounds = screen.geometry()
        probes = {"left": QPoint(bounds.left() - 1, cursor.y()),
                  "right": QPoint(bounds.right() + 1, cursor.y()),
                  "top": QPoint(cursor.x(), bounds.top() - 1),
                  "bottom": QPoint(cursor.x(), bounds.bottom() + 1)}
        return {side for side, point in probes.items()
                if QApplication.screenAt(point) not in (None, screen)}

    def leave_dock_for_drag(self):
        self.gesture_policy.cancel_feedback()
        if self.dock:
            self.note("dock_interrupt", side=self.dock.side, phase=self.dock_phase)
            self.edge_policy.start_drag()
            self.clear_dock()
            self.origin.setX(self.grab_point.x() - self.width() // 2)
            self.sync_action()

    def mouseMoveEvent(self, event):
        if self.gesture is None:
            return
        cursor = event.globalPosition().toPoint()
        if self.machine.move(self.gesture, self.point_fields(cursor)):
            if self.machine.update().action in (Action.LIFT, Action.HOVER):
                self.move_toward(cursor)
                self.sync_action()
            event.accept()

    def finish_gesture(self, cursor=None):
        gesture = getattr(self, "gesture", None)
        if gesture is None:
            return
        if cursor is not None:
            self.machine.move(gesture, self.point_fields(cursor))
            if self.machine.update().action in (Action.LIFT, Action.HOVER):
                self.move_toward(cursor)
        action = self.machine.update().action
        if self.dock_sides and action in (Action.LIFT, Action.HOVER) and self.drag_screen and cursor:
            area = self.drag_screen.availableGeometry()
            shared = self.shared_edges(self.drag_screen, cursor)
            for side, edge in (("left", area.left()), ("right", area.right())):
                if side in self.dock_sides and abs(cursor.x() - edge) <= DOCK_TRIGGER_PX and side not in shared:
                    self.drop_target = side, self.drag_screen
                    break
        if self.machine.release(gesture):
            self.gesture = None
            self.wake()
            self.hold_armed_pose = False
            self.note("release", x=self.x(), y=self.y(), gesture=gesture)
            if not self.dock:
                self.play_tap_feedback(gesture, cursor is not None)
                self.sync_action()

    def play_tap_feedback(self, gesture, accepted):
        state = self.machine.update()
        self.gesture_policy.on_release(gesture, accepted=accepted, state=state)
        track = self.gesture_policy.take_feedback(state, self.pack.tracks)
        if track and track != "idle":
            duration = self.pack.tracks[track].ends[-1]
            if self.machine.set_interaction_duration(state.animation_id, duration):
                self.manual = state.animation_id, track
                self.note("tap_feedback", track=track, gesture=gesture, duration_ms=duration)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.gesture is None:
            return
        self.finish_gesture(event.globalPosition().toPoint())
        event.accept()

    def event(self, event):
        if event.type() == QEvent.UngrabMouse:
            self.finish_gesture()
        return super().event(event)

    def closeEvent(self, event):
        self.closing = True
        journal.emit("window_close")
        self.timer.stop()
        self.clear_dock()
        if self.quota_client:
            self.quota_client.close()
        if self.controls:
            self.controls.close()
            if self.controls.tray:
                QApplication.instance().quit()
        self.buffer.close()
        super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    bundled_pack = Path(sys.executable).parent / "assets" if getattr(sys, "frozen", False) else None
    parser.add_argument("pack", type=Path, nargs="?", default=bundled_pack)
    parser.add_argument("--diagnostics", type=Path)
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--startup-report", type=Path)
    checks.add_argument("--playback-report", type=Path, help="Measure demo playback on each screen and exit")
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--pose-map", type=Path)
    parser.add_argument("--demo-quota", action="store_true", help="Use mock quota and skip the AG CLI")
    parser.add_argument("--quota-history", type=Path, help="Use a separate quota-history file")
    parser.add_argument("--preferences", type=Path, help="Use a separate settings file")
    parser.add_argument("--self-test-report", type=Path, help="Check every bundled frame and exit")
    args = parser.parse_args()
    if args.pack is None:
        parser.error("a motion pack is required when running from source")
    if args.diagnostics:
        journal.path = args.diagnostics
        journal.start()
    instance = None
    if not (args.self_test_report or args.startup_report or args.playback_report):
        from instance_guard import Instance
        instance = Instance(Preferences(args.preferences).path)
        if not instance.acquire():
            notified = instance.notify()
            journal.emit("already_running", notified=notified)
            return 0
    sidecar = args.pose_map or args.pack / "pose-transitions.json"
    entries = PoseEntries(args.pack / "index.json", sidecar if args.pose_map or sidecar.is_file() else None)
    pack = MotionPack(args.pack)
    if args.self_test_report:
        count = 0
        for name, track in pack.tracks.items():
            for index in range(len(track.frames)):
                pack.decode(name, index)
                count += 1
        report = {"version": VERSION, "status": "ok", "tracks": len(pack.tracks), "frames": count,
                  "canvas": pack.size, "pose_map": sidecar.is_file()}
        args.self_test_report.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return 0
    app = QApplication(sys.argv[:1])
    app.setApplicationVersion(VERSION)
    app.commitDataRequest.connect(lambda manager: journal.emit("session_end_request"))
    app.aboutToQuit.connect(lambda: journal.emit("about_to_quit"))
    widget = Pet(pack, args.trace, entries, live_quota=not (args.demo_quota or args.playback_report),
                 history_path=args.quota_history, preferences=Preferences(args.preferences))
    if args.playback_report:
        widget.ambient_enabled = False
        if widget.controls:
            widget.controls.fullscreen_timer.stop()
        from playback_check import run
        return run(widget, args.playback_report)
    if args.startup_report:
        widget.startup_report = args.startup_report
        if widget.controls:
            widget.controls.fullscreen_timer.stop()
        widget.setAttribute(Qt.WA_ShowWithoutActivating)
        widget.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    app.setQuitOnLastWindowClosed(widget.controls.tray is None)
    widget.move(app.primaryScreen().availableGeometry().center() - QPoint(widget.width() // 2, widget.height() // 2))
    if not args.startup_report and widget.controls.preferences.options.start_hidden and widget.controls.tray:
        widget.timer.stop()
    else:
        widget.show()
    if instance:
        def activate():
            widget.controls.find_pet()
            journal.emit("reactivated")
        instance.attach(activate)
    journal.emit("window_ready", visible=widget.isVisible(), tray=bool(widget.controls.tray))
    try:
        code = app.exec()
    finally:
        if instance:
            instance.close()
    journal.emit("event_loop_exit", code=code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())




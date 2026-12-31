"""Antigravity desktop pet."""
import argparse
from datetime import date
import json
from pathlib import Path
import sys
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QWidget

from action_state import Action, ActionMachine, Phase
from companion_state import MILESTONES, CompanionStore, resolve_stage, tune_tap_feedback
from companion_personal import Personalization, ReactionBubble, reaction
from diagnostics import TITLE, VERSION, journal
from desktop_controls import DesktopControls
from dock_playback import DockPlayback, SIDES, SLIDE_MS, supports_docking
import placement
from drag_position import clamp_origin, physical_point, shared_sides
from edge_dock import DockPhase, EdgeDockPolicy, PlaybackIntent
from frame_clock import next_delay
from idle_policy import IdlePolicy
from mood_expression import draw_expression
from pet_layers import body_transform, build_classic_parts, classic_frame, classic_supported, live_pose_key
from pet_life import Life
from pupil_follow import Pupils, centres
from pet_behavior import Attention, Gaze, Mood, pose, tap_region, tap_track
from PySide6.QtGui import QCursor
from gesture_policy import GesturePolicy
from motion import FrameBuffer, MotionPack
from pet_preferences import Preferences
from quota_alerts import QuotaAlerts
from quota_client import QuotaClient
from star_card_style import menu_style
from transitions import Entry, PoseEntries

TRACKS = {
    Action.IDLE: "idle", Action.INTERACTION: "idle", Action.STAR_DIAL: "quota",
    Action.LIFT: "lift", Action.HOVER: "hold", Action.LAND: "land",
}
LOOPS = {"idle", "hold"}
# In the current landing art, frame 20 ends the initial descent.
LAND_DESCENT_FRAMES = 20
DOCK_TRIGGER_PX = 16
INTERACTIONS = {
    "stretch_rub": "伸懒腰·揉眼睛",
    "desk": "趴桌", "rub": "揉眼睛", "drink": "喝饮料", "wave_both": "双手挥手",
    "blink": "眨眼", "ear_twitch": "抖耳", "wave": "招手", "pat": "摸头",
    "happy": "开心", "shy": "害羞", "tail_glance": "回头看尾巴",
    "stretch": "伸懒腰", "yawn": "打哈欠", "gaze_left": "看左侧", "gaze_right": "看右侧",
}


class Pet(QWidget):
    def __init__(self, pack, trace=None, entries=None, *, live_quota=False, history_path=None,
                 preferences=None, companion_path=None, persist_position=True, allow_hotkeys=False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_QuitOnClose, True)
        self.setWindowTitle(TITLE)
        self.setFixedSize(256, 256)
        self.setFocusPolicy(Qt.StrongFocus)
        self.base_pack = self.pack = pack
        self.costume_timer = QTimer(self)
        self.costume_timer.setSingleShot(True)
        self.costume_timer.timeout.connect(self.update)
        self.costume_start = None
        self.costume = "original"
        self.costume_accent = None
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
        self.chat_animation_id = None
        self.ambient_id = None
        self.idle_policy = IdlePolicy()
        self.mood = Mood(self.now_ms)
        self.attention = Attention()
        self.gaze = None
        self.pupils = Pupils()
        self.gaze_sample_at = 0
        self.press_region = None
        self.last_chat_cue = None
        self.last_tap_track = None
        self.ambient_enabled = True
        self.hold_armed_pose = False
        self.dock_sides = tuple(side for side in SIDES if supports_docking(pack.tracks, (side,)))
        self.edge_policy = EdgeDockPolicy(pack.tracks, clock=self.now_ms)
        self.gesture_policy = GesturePolicy(clock=self.now_ms)
        self.quota_alerts = QuotaAlerts()
        self.quota_client = QuotaClient(self, history_path=history_path) if live_quota else None
        self.has_quota = bool(self.dock_sides or live_quota)
        self._quota_ui = None
        if live_quota:
            self.quota_client.changed.connect(self.note_quota_state)
            if not preferences or preferences.options.refresh_minutes:
                QTimer.singleShot(0, self, self.quota_client.refresh)
        self.persist_position = persist_position and preferences is not None
        self.stable_position = None
        self.watched_screens = set()
        self.topology_timer = QTimer(self)
        self.topology_timer.setSingleShot(True)
        self.topology_timer.timeout.connect(self.reconcile_screens)
        app = QApplication.instance()
        app.screenRemoved.connect(self.remove_screen)
        app.screenAdded.connect(self.watch_screen)
        for screen in app.screens():
            self.watch_screen(screen, initial=True)
        self.frame = None
        self.presented = None
        self.composite = None
        self.source_surface = None
        self._bridge_buffers = []
        self._paint_key = self._paint_hit = self._source_hit = None
        self._frame_pose = None
        self.entry_map = entries
        self.entry = None
        self.source_frame = None
        self.mix = 1.0
        self.first_entry_ready = False
        self.entry_started_ms = self.now_ms()
        self.changed = 0
        self.settle_y = 0.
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
        self._middle_press = None
        self._double_tail = False
        resolved_companion = (
            Path(companion_path) if companion_path is not None
            else (preferences.path.parent / "companion-state-v1.json" if preferences is not None else None)
        )
        self.companion = CompanionStore(resolved_companion)
        self.personal = Personalization(resolved_companion)
        from memory_book import MemoryBook
        self.book = MemoryBook(resolved_companion)
        self.book.restore(self.mood)
        self.life = Life()
        self.life_last_ns = time.perf_counter_ns()
        self._drag_vx = 0.0
        self._drag_vel_time = time.perf_counter()
        self._last_cursor_pos = None
        self._last_cursor_moved_ns = 0
        self.life.sync_mood(self.mood.read(), quiet=(self.idle_policy.activity == "quiet"))
        self._last_life_mood = (self.mood.changed, self.mood.current)
        self.interrupt_track = None
        self.interrupt_phase = 0.0
        self.interrupt_duration_s = 1.0
        self.interrupt_started = 0.0
        self._classic_parts = None
        self._live_frame = False
        self._classic_key = None
        self.reaction_bubble = None
        self.last_reaction = None
        self.companion.record_presence()
        self.sync_action()
        # Live idle uses the layer rig, never the prefetched raster frames.
        if self.action != "idle" or not classic_supported(self.base_pack):
            self.buffer.get(0)
        if preferences:
            self.controls = DesktopControls(self, preferences)
            self.controls.start(allow_hotkeys=allow_hotkeys)

    @property
    def quota_ui(self):
        if self.has_quota and self._quota_ui is None:
            from dock_quota import DockQuota
            panel = DockQuota(self, self.quota_client)
            panel.groups.currentTextChanged.connect(lambda: self.quota_alerts.select(panel.group))
            panel.badge.installEventFilter(self)
            panel.detail.installEventFilter(self)
            if self.preferences:
                panel.set_theme(self.preferences.options.theme)
            self._quota_ui = panel
        return self._quota_ui

    def note(self, event, **fields):
        if event in ("quota_read", "desktop_move_screen"):
            journal.emit(event, **fields)
        if self.trace:
            with self.trace.open("a", encoding="utf8") as stream:
                print(json.dumps(dict(event=event, action=self.action,
                                      monotonic_ns=time.perf_counter_ns(), **fields)), file=stream)

    def note_quota_state(self):
        client = self.quota_client
        preferred = self.preferences.options.quota_group if self.preferences else ""
        text = self.quota_alerts.consume(client, preferred)
        if (text and self.controls and self.preferences.quota_alerts and self.controls.care.can_nudge()):
            if self.reaction_bubble is None:
                self.reaction_bubble = ReactionBubble(self)
            self.reaction_bubble.present(text, self.preferences.options.theme, important=False)
        if not client.busy:
            self.note("quota_read", status=client.state.status, version=client.version,
                      group_count=len(client.state.groups), history_count=len(client.history),
                      **client.diagnostic)

    @staticmethod
    def now_ms():
        return time.perf_counter_ns() // 1_000_000

    def advance_life(self):
        now_ns = time.perf_counter_ns()
        dt = max(0.0, min((now_ns - self.life_last_ns) / 1e9, 0.06))
        self.life_last_ns = now_ns
        quiet = self.idle_policy.activity == "quiet"
        if (quiet or self.dock or (self._quota_ui and self._quota_ui.detail.isVisible())
                or (self.preferences and not self.preferences.options.follow_cursor)):
            pointer = (0.0, 0.0)
        elif self.ambient_enabled:
            cursor = QCursor.pos()
            screen = self.screen()
            if screen and screen.geometry().contains(cursor):
                if (self._last_cursor_pos is None
                        or (cursor - self._last_cursor_pos).manhattanLength() > 1):
                    self._last_cursor_pos = cursor
                    self._last_cursor_moved_ns = now_ns
                d = cursor - self.geometry().center()
                s = 320.0 / max(1, self.width())
                pointer = (d.x() * s, d.y() * s + 50.0)
            else:
                pointer = None
        else:
            pointer = (0.0, 0.0)
        mood_token = (self.mood.changed, self.mood.current)
        if mood_token != self._last_life_mood:
            self._last_life_mood = mood_token
            self.life.react_mood(self.mood.read(), quiet=quiet)
        else:
            self.life.sync_mood(self.mood.read(), quiet=quiet)
        self.life.advance(dt, pointer, self._drag_vx, quiet=quiet)
        self._drag_vx *= max(0.0, 1.0 - dt * 9.0)
        if self.interrupt_track and self.life.release_mix >= 1.0:
            self.interrupt_track = None
            self.life.clear_interrupt()

    def sync_action(self, dock_frame=None):
        state = self.machine.update()
        track = dock_frame.track if dock_frame else TRACKS[state.action]
        if not dock_frame and state.action == Action.INTERACTION and self.manual:
            manual_id, manual_track = self.manual
            if state.animation_id == manual_id:
                track = manual_track
        if track != self.action:
            previous_action = self.action
            previous_started = self.track_started
            previous = self.presented[:2] if self.presented else None
            from costume_motion import RIGGED
            live_set = (
                (RIGGED | {"lift", "hold", "land"}) if self.costume != "original"
                else ({"idle", "lift", "hold", "land"} if classic_supported(self.base_pack) else set())
            )
            both_live = not dock_frame and previous_action in live_set and track in live_set
            self.entry = None if both_live else (self.entry_map.find(previous, track) if self.entry_map else None)
            self.settle_y = 0.
            if previous and not self.entry and not dock_frame and not both_live:
                source, index = previous
                if source in ("desk", "rub", "stretch_rub", "drink", "wave_both") or track in ("desk", "rub", "stretch_rub", "drink", "wave_both"):
                    ends = self.pack.tracks[source].ends
                    phase = (ends[index-1] if index else 0)/ends[-1]
                    # Align the eye line on interruption without blending incompatible hands.
                    self.settle_y = max(-18., min(18., pose(source, phase)[1]))
            if not dock_frame and state.action == Action.LIFT:
                if self.costume != "original" and previous_action in RIGGED and previous_action != "idle":
                    prev_track = self.pack.tracks[previous_action]
                    prev_dur_ms = max(1, prev_track.ends[-1])
                    if self.frame and self.frame[0] == previous_action:
                        prev_idx = min(len(prev_track.ends) - 1, max(0, self.frame[1]))
                        prev_elapsed = prev_track.ends[prev_idx - 1] if prev_idx else 0
                        prev_phase = prev_elapsed / prev_dur_ms
                    else:
                        prev_phase = min(1.0, max(0.0, (time.perf_counter() - previous_started) * 1000.0 / prev_dur_ms))
                    self.interrupt_track = previous_action
                    self.interrupt_phase = prev_phase
                    self.interrupt_duration_s = max(0.1, prev_dur_ms / 1000.0)
                    self.interrupt_started = self.life.clock
                    self.life.grab(interrupt=True)
                else:
                    self.interrupt_track = None
                    self.life.grab(interrupt=False)
                if self.costume == "original" and classic_supported(self.base_pack) and previous_action not in live_set and self.presented:
                    self.entry = Entry(0, 0.0, 0.0, 140)
                    self.settle_y = 0.
            elif not dock_frame and state.action == Action.LAND:
                if self.life.held:
                    self.life.drop()
                    self._drag_vx = 0.0
                self.interrupt_track = None
                self.life.clear_interrupt()
            else:
                if self.life.held and state.action not in (Action.LIFT, Action.HOVER):
                    self.life.drop()
                    self._drag_vx = 0.0
                if state.action not in (Action.LIFT, Action.HOVER):
                    self.interrupt_track = None
                    self.life.clear_interrupt()
            self.source_frame = self.presented if self.entry else None
            self.source_surface = self.composite if self.entry else None
            self._source_hit = self._paint_hit if self.entry else None
            self.entry_started_ms = self.now_ms()
            self.first_entry_ready = False
            self.mix = 0.0 if self.entry else 1.0
            if track == "idle":
                self.idle_policy.reset()
            elif state.action == Action.LIFT:
                self.mood.respond("lift")
            self.action = track
            self.track_started = time.perf_counter()
            self.buffer.select(track)
            self.wake()
            self.note("action", animation_id=state.animation_id,
                      land_from=state.land_from_lift_progress,
                      previous_frame=previous,
                      entry_frame=self.entry.frame if self.entry else None)
        return state

    def sync_focus(self):
        focus = getattr(getattr(self, "controls", None), "focus_session", None)
        if getattr(focus, "capsule", None):
            focus.capsule.queue()

    def wake(self):
        if not self.closing and self.isVisible():
            self.timer.start(0)

    def set_pet_size(self, size):
        if size not in (256, 320) or (self.width(), self.height()) == (size, size):
            return
        old_center = self.geometry().center()
        self.composite = self._paint_hit = self._paint_key = None
        self.setFixedSize(size, size)
        if self.dock and self.dock_screen:
            area = self.dock_screen.availableGeometry()
            x = area.left() if self.dock.side == "left" else area.right() - size + 1
            y = max(area.top(), min(self.y(), area.bottom() - size + 1))
            self.move(x, y)
            if self.dock.side in self.dock_edges(self.dock_screen):
                self.clear_dock(remember=False)
                self.sync_surfaces()
            elif self._quota_ui and self._quota_ui.badge.isVisible():
                self._quota_ui.anchor()
            self.remember_position()
        else:
            screen = self.screen() or QApplication.primaryScreen()
            if not screen:
                return
            area = screen.availableGeometry()
            x = max(area.left(), min(old_center.x() - size // 2, area.right() - size + 1))
            y = max(area.top(), min(old_center.y() - size // 2, area.bottom() - size + 1))
            self.move(x, y)
            self.remember_position()
        if self._quota_ui and self._quota_ui.detail.isVisible():
            self._quota_ui.position_detail()
        self.update()

    def showEvent(self, event):
        self.life_last_ns = time.perf_counter_ns()
        if self.action == "idle":
            self.track_started = time.perf_counter()
        super().showEvent(event)
        self.wake()

    def interrupt_ambient(self):
        self.gaze = None
        if self.ambient_id is not None:
            self.machine.finish_playback(self.ambient_id)
            self.ambient_id = None

    def hideEvent(self, event):
        self.interrupt_track = None
        self.life.clear_interrupt()
        if self.life.held:
            self.life.drop()
        self._drag_vx = 0.0
        self.pupils.clear()
        self.dismiss_reaction()
        self.interrupt_ambient()
        self.idle_policy.reset()
        self.attention.clear()
        self.timer.stop()
        self.costume_timer.stop()
        self.costume_start = None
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

    def follow_pointer(self):
        now = self.now_ms()
        if now < self.gaze_sample_at:
            return None
        self.gaze_sample_at = now + 65
        if self.preferences and not self.preferences.options.follow_cursor:
            self.attention.clear()
            return None
        cursor = QCursor.pos()
        if not self.screen().geometry().contains(cursor):
            self.attention.clear()
            return None
        delta = cursor - self.geometry().center()
        track = self.attention.sample(now, delta.x(), delta.y(), self.width(), self.idle_policy.activity)
        return track if track in self.pack.tracks else None

    def advance_gaze(self, state):
        if not self.gaze:
            return
        if state.animation_id != self.ambient_id or state.action != Action.INTERACTION:
            self.gaze = None
            return
        cursor = QCursor.pos()
        delta = cursor - self.geometry().center()
        if (not self.ambient_enabled or not self.screen().geometry().contains(cursor)
                or self.dock or (self._quota_ui and self._quota_ui.detail.isVisible())
                or (self.preferences and not self.preferences.options.follow_cursor)):
            self.gaze.returning = True
        x = self.gaze.advance(self.now_ms(), delta.x(), delta.y(), self.width())
        if x is None:
            self.interrupt_ambient()
        elif abs(x) > .02:
            side = "left" if x < 0 else "right"
            name = "gaze_" + side
            if name in self.pack.tracks:
                self.manual = self.ambient_id, name
                self.attention.last = side
            else:
                self.gaze.returning = True

    def update_frame(self):
        if self.closing or not self.isVisible():
            return
        state = self.machine.update()
        self.advance_gaze(state)
        if (self.ambient_enabled and state.phase == Phase.IDLE and self.action == "idle" and not self.dock
                and not self.drop_target and self.gesture is None):
            elapsed = (time.perf_counter() - self.track_started) * 1000
            duration = self.pack.tracks["idle"].ends[-1]
            blocked = self._quota_ui and self._quota_ui.detail.isVisible()
            focusing = (self.controls and self.controls.focus_session.state.kind == "专注"
                        and self.controls.focus_session.alarm.isActive())
            if blocked or focusing:
                self.attention.clear()
            else:
                track = self.follow_pointer()
                if track is None and elapsed >= (self.idle_policy.loop + 1) * duration:
                    track = self.mood.sample_idle(self.idle_policy, elapsed, duration, self.pack.tracks)
                if track:
                    self.start_interaction(track, manual=False)
                    self.ambient_id = self.machine.update().animation_id
                    if track in ("gaze_left", "gaze_right"):
                        now = self.now_ms()
                        self.gaze = Gaze(now, now, now)
                        self.machine.set_interaction_duration(self.ambient_id, 4000)
                        self.mood.respond("gaze")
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
            if not self.dock:
                self.remember_position()
        dock_frame = self.update_dock() if self.dock else None
        if dock_frame and dock_frame.phase != self.dock_phase:
            self.dock_phase = dock_frame.phase
            self.note("dock_phase", side=self.dock.side, phase=self.dock_phase, index=dock_frame.index)
            if self.dock_phase == "rest":
                self.quota_ui.anchor()
        slide = dock_frame.slide if dock_frame else 0.0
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
            entry_age = self.now_ms() - self.entry_started_ms
            elapsed, amount = self.entry.sample(entry_age / track.ends[-1], track.ends[-1], start)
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
        if self.gaze and action in ("gaze_left", "gaze_right"):
            # Both clips share a neutral start. Reverse through that pose
            # instead of jumping straight from one extreme to the other.
            elapsed = abs(self.gaze.position) * track.ends[-1] * .43
            index = track.frame_at(elapsed)
            delay = 16 if abs(self.gaze.position - self.gaze.target) > .02 or self.gaze.returning else 33
        elif not dock_frame:
            index = track.frame_at(elapsed, action in LOOPS)
            if amount < 1:
                delay = 8
            else:
                delay = next_delay(track.ends, index, elapsed, loop=action in LOOPS,
                                   start=start, blend_ms=self.entry.blend_ms if self.entry else 0)
        eyes = ()
        if (self.ambient_enabled and (action == "idle" or self.gaze)
                and not self.dock and self.gesture is None and not self.drop_target
                and self.idle_policy.activity != "quiet"
                and not (self._quota_ui and self._quota_ui.detail.isVisible())
                and (not self.preferences or self.preferences.options.follow_cursor)):
            eyes = centres(action, (track.ends[index-1] if index else 0) / track.ends[-1])
        if self.settle_y and index and track.ends[index-1] >= 180:
            self.settle_y = 0.
        point = None
        if eyes:
            cursor = QCursor.pos()
            if self.screen().geometry().contains(cursor):
                pos = self.mapFromGlobal(cursor)
                point = (pos.x()*320/self.width(), pos.y()*320/self.width())
        self.pupils.advance(self.now_ms(), eyes, point)
        if not self.dock:
            self.advance_life()
        else:
            self.life_last_ns = time.perf_counter_ns()
        from costume_motion import RIGGED
        live_mode = None
        if not dock_frame:
            if self.costume != "original":
                if self.interrupt_track and self.life.interrupted:
                    live_mode = "interrupt"
                elif action in ("lift", "hold", "land"):
                    live_mode = "grab_rig"
                elif action in RIGGED:
                    live_mode = "rig"
            elif action in ("idle", "lift", "hold", "land") and classic_supported(self.base_pack):
                live_mode = "classic"
        if not dock_frame and live_mode is not None:
            cursor_active = (time.perf_counter_ns() - self._last_cursor_moved_ns) < 1_500_000_000
            life_delay = (
                16 if (self.life.is_active() or action != "idle" or cursor_active)
                else (50 if self.idle_policy.activity == "quiet" else 33)
            )
            # A live idle pose is sampled from the monotonic life clock. Source
            # frame boundaries would add short, uneven ticks between samples.
            if action == "idle" and amount >= 1 and not self.settle_y:
                delay = life_delay
            else:
                delay = life_delay if delay is None else min(delay, life_delay)
        self.schedule(delay)
        moved = False
        frame_pose = None
        if live_mode in ("interrupt", "grab_rig", "rig"):
            from costume_motion import draw
            from wardrobe import STYLES
            if live_mode == "interrupt":
                render_action = self.interrupt_track
                phase = min(1.0, self.interrupt_phase + (self.life.clock - self.interrupt_started) / self.interrupt_duration_s)
            elif live_mode == "grab_rig":
                render_action = "idle"
                phase = (self.life.clock % 4.0) / 4.0
            else:
                render_action = action
                dur = max(1, track.ends[-1])
                phase = (elapsed % dur) / dur if action in LOOPS else min(1.0, max(0.0, elapsed / dur))
            phase = round(phase, 3)
            key = (self.costume, live_pose_key(self.life, phase=phase, track=render_action))
            moved = key != self.pose_key
            if moved:
                gaze = None if render_action == "tail_glance" else self.life.gaze
                self.pose_image = draw(None, 1, render_action, phase, STYLES[self.costume], gaze, self.life)
                self.pose_key = key
            image = self.pose_image
            frame_pose = (render_action, phase)
            pixels = b""
        elif live_mode == "classic":
            if self._classic_parts is None:
                self._classic_parts = build_classic_parts(self.base_pack)
            ckey = live_pose_key(self.life)
            moved = ckey != self._classic_key or not self.frame or not self._live_frame
            if moved:
                image = classic_frame(self.base_pack, self.life, self._classic_parts)
                self._classic_key = ckey
            else:
                image = self.frame[2]
            pixels = b""
        if (self.frame and self.frame[:2] == (action, index)
                and self._live_frame == bool(live_mode) and not moved
                and (not live_mode or self.frame[2] is image)):
            self.mix = amount
            self.request_frame_paint()
            return
        if live_mode is not None:
            bbox = (0, 0, 320, 320)
        else:
            if self.frame is None and getattr(self, "switching_costume", False):
                # Avoid a blank pet while the replacement buffer warms up.
                pixels = self.pack.decode(action, index)
            else:
                pixels = self.buffer.get(index)
            self.switching_costume = False
            if pixels is None:
                self.schedule(2)
                self.request_frame_paint()
                return
            _, _, x, y, w, h, _ = track.frames[index]
            image = QImage(pixels, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied) if pixels else QImage()
            bbox = (x, y, w, h)
        self.switching_costume = False
        first = not self.frame or self.frame[0] != action
        self.frame = (action, index, image, pixels, bbox)
        self._live_frame = bool(live_mode)
        self._frame_pose = frame_pose
        self.first_entry_ready = True
        self.mix = amount
        self.changed += 1
        if self.trace and (first or index == 0 or (self.changed % 12 == 0)):
            self.note("frame", index=index, bridge_mix=round(amount, 3))
        self.request_frame_paint()

    def image_rect(self, frame):
        action, _, _, pixels, (x, y, w, h) = frame
        if (x, y, w, h) == (0, 0, 320, 320) and not pixels:
            dy = 0.0
            if self.settle_y and action == self.action:
                track = self.pack.tracks[action]
                elapsed = track.ends[frame[1]-1] if frame[1] else 0
                t = max(0., 1-elapsed/180)
                dy = self.settle_y*t*t*(3-2*t)*self.height()/320
            return QRectF(0.0, dy, self.width(), self.height())
        track = self.pack.tracks[action]
        side = self.width() * track.scale
        scale = side / self.pack.size
        dx = (self.width() - side) / 2 + self.width() * track.offset[0]
        dy = self.height() - side + self.height() * track.offset[1]
        if self.settle_y and action == self.action:
            elapsed = track.ends[frame[1]-1] if frame[1] else 0
            t = max(0., 1-elapsed/180)
            dy += self.settle_y*t*t*(3-2*t)*self.height()/320
        return QRectF(dx + x * scale, dy + y * scale, w * scale, h * scale)

    def bridge_image(self, targets):
        dpr = self.devicePixelRatioF()
        size = QSize(round(self.width() * dpr), round(self.height() * dpr))
        # An interrupted bridge keeps its previous output as a read-only source.
        self._bridge_buffers = [image for image in self._bridge_buffers
                                if image.size() == size and image.devicePixelRatio() == dpr]
        surface = next((image for image in self._bridge_buffers if image is not self.source_surface), None)
        if surface is None:
            surface = QImage(size, QImage.Format_ARGB32_Premultiplied)
            surface.setDevicePixelRatio(dpr)
            self._bridge_buffers.append(surface)
        surface.fill(Qt.transparent)
        painter = QPainter(surface)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        old, incoming = targets
        painter.setOpacity(1 - self.mix)
        painter.drawImage(old, self.source_surface if self.source_surface is not None else self.source_frame[2])
        painter.setCompositionMode(QPainter.CompositionMode_Plus)
        painter.setOpacity(self.mix)
        painter.drawImage(incoming, self.frame[2])
        painter.end()
        return surface

    def bridge_targets(self, target):
        dx, dy = self.entry.dx * self.width(), self.entry.dy * self.height()
        old = QRectF(self.rect()) if self.source_surface is not None else self.image_rect(self.source_frame)
        return old.translated(dx * self.mix, dy * self.mix), target.translated(
            -dx * (1 - self.mix), -dy * (1 - self.mix))

    def frame_presentation(self):
        if not self.frame or self.frame[2].isNull():
            return None
        name, index = self.frame[:2]
        transform = body_transform(self.width(), self.life) if not self.dock and name not in ("desk", "quota") else QTransform()
        target = self.image_rect(self.frame)
        if self.dock and name == "idle" and self.dock_phase in ("slide", "enter"):
            direction = -1 if self.dock.side == "left" else 1
            shift = 1.0 if self.dock_phase == "enter" else self.slide
            target.translate(direction * self.width() * shift, 0)
        frozen = name != self.action and self.composite is not None
        bridge = bool(self.source_frame and self.entry and self.mix < 1.0 and name == self.action)
        eyes, expression = (), None
        if not frozen and self.costume == "original" and not self.dock and self.idle_policy.activity != "quiet":
            ends = self.pack.tracks[name].ends
            progress = (ends[index-1] if index else 0) / ends[-1]
            if not self._live_frame and self.mix >= 1 and name == self.action:
                if any(dx*dx + dy*dy >= .07**2 for dx, dy in self.pupils.offsets):
                    eyes = centres(name, progress)
            age = self.now_ms() - self.mood.changed
            mood = self.mood.read()
            if self.mix >= .95 and mood != "calm" and 0 <= age < 1750:
                expression = (name, progress, mood, age // 16 * 16)
        return transform, target, frozen, bridge, eyes, expression

    def request_frame_paint(self):
        presentation = self.frame_presentation()
        key = None
        if presentation is not None:
            transform, target, frozen, bridge, eyes, expression = presentation
            source = (id(self.source_frame), id(self.source_surface), self.entry, self.mix) if bridge else None
            gaze = tuple((round(dx, 2), round(dy, 2)) for dx, dy in self.pupils.offsets) if eyes else ()
            image = self.composite if frozen else self.frame[2]
            key = (image.cacheKey(), transform, target, frozen, source, eyes, gaze, expression)
        if key != self._paint_key:
            self._paint_key = key
            self.update()

    def region_geometry(self, frame, live, pose=None):
        name, index = frame[:2]
        ends = self.pack.tracks[name].ends
        name, progress = pose or (name, (ends[index-1] if index else 0) / ends[-1])
        return frame[4], 320 if live else self.pack.size, name, progress

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        previous_hit, self._paint_hit = self._paint_hit, None
        presentation = self.frame_presentation()
        if self.costume_start is not None:
            # A brief ease-in keeps a single silhouette, including during hand poses.
            t = min(1., max(0., (self.now_ms() - self.costume_start) / 165))
            if t >= 1 or self.dock:
                self.costume_start = None
            else:
                painter.setOpacity(.80 + .20 * t*t*(3-2*t))
                self.costume_timer.start(16)
        if presentation is not None:
            transform, target, frozen, bridge, eyes, expression = presentation
            painter.setWorldTransform(transform, True)
            opacity = painter.opacity()
            if frozen:
                painter.drawImage(QRectF(self.rect()), self.composite)
                if previous_hit:
                    self._paint_hit = (transform.inverted()[0], *previous_hit[1:4], opacity)
            else:
                surface = self.frame[2]
                bounds = target
                geometry = self.region_geometry(self.frame, self._live_frame, self._frame_pose)
                regions = [(surface, target, target, geometry, 1.)]
                if bridge:
                    old, incoming = self.bridge_targets(target)
                    self.composite = surface = self.bridge_image((old, incoming))
                    bounds = QRectF(self.rect())
                    regions = [(self.frame[2], incoming, bounds, geometry, self.mix)]
                    if self.source_surface is None:
                        live = self.source_frame[4] == (0, 0, 320, 320) and not self.source_frame[3]
                        geometry = self.region_geometry(self.source_frame, live)
                        regions.append((self.source_frame[2], old, bounds, geometry, 1 - self.mix))
                    elif self._source_hit:
                        _, _, source_bounds, source_regions, _ = self._source_hit
                        mapping = QTransform()
                        mapping.translate(old.x(), old.y())
                        mapping.scale(old.width() / source_bounds.width(), old.height() / source_bounds.height())
                        mapping.translate(-source_bounds.x(), -source_bounds.y())
                        for original, rect, clip, geometry, weight in source_regions:
                            weight *= 1 - self.mix
                            if weight >= 1 / 255:
                                mapped_clip = mapping.mapRect(clip).intersected(bounds)
                                regions.append((original, mapping.mapRect(rect), mapped_clip, geometry, weight))
                else:
                    self.composite = None
                    if self.mix >= 1:
                        self.source_frame = self.source_surface = self._source_hit = None
                painter.drawImage(bounds, surface)
                self._paint_hit = (transform.inverted()[0], surface, bounds, regions, opacity)
                self.presented = self.frame
                if eyes:
                    self.pupils.paint(painter, self.frame[2], target, self.width(), eyes)
                if expression:
                    draw_expression(painter, self.width(), *expression, blush=not self._live_frame)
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

    def dismiss_reaction(self):
        if self.reaction_bubble is not None:
            self.reaction_bubble.timer.stop()
            self.reaction_bubble.hide()

    def record_companion(self, kind, **meta):
        previous = self.companion.snapshot.milestones
        snap = self.companion.record_interaction(kind)
        unlocked = tuple(m.title for m in MILESTONES
                         if m.id in snap.milestones and m.id not in previous)
        if kind != "chat" or self.accepts_chat_reaction():
            self.mood.respond(kind, meta.get("track"))
        self.book.record(kind, self.mood.read())
        self.last_chat_cue = meta.get("cue") if kind == "chat" else None
        self.last_tap_track = meta.get("track") if kind == "tap" else None
        self.last_reaction_day = date.today()
        self.last_reaction = (kind, snap.interactions[kind], unlocked)
        names = self.personal.names
        if names.bubbles and self.isVisible() and self.gesture is None and not self.closing:
            if self.reaction_bubble is None:
                self.reaction_bubble = ReactionBubble(self)
                self.sync_focus()
            theme = self.preferences.options.theme if self.preferences else "dark"
            line = reaction(names, *self.last_reaction, level=resolve_stage(snap).level, tap=self.last_tap_track,
                            chat=self.last_chat_cue)
            self.reaction_bubble.present(line, theme,
                                         important=bool(unlocked))
        self.note("companion", kind=kind, days=snap.active_days_count, points=snap.total_points,
                  **({} if kind == "chat" else meta))
        if self.controls and self.controls.companion is not None and self.controls.companion.isVisible():
            self.controls.companion.refresh()

    def reset_companion(self):
        self.companion.reset()
        self.mood.reset()
        self.last_chat_cue = None
        self.last_tap_track = None
        self.last_reaction = None
        self.dismiss_reaction()
        self.note("companion_reset")
        if self.controls and self.controls.companion is not None and self.controls.companion.isVisible():
            self.controls.companion.refresh(notice="已重置离线陪伴记录")

    def start_quota(self):
        self.interrupt_ambient()
        self.interrupt_chat()
        if self.dock:
            self.quota_ui.open()
            self.record_companion("quota")
            return
        track = self.gesture_policy.request_star_dial(self.machine.update(), self.pack.tracks,
                                                     manual=True)
        if track == "quota" and self.machine.play_star_dial(self.pack.tracks[track].ends[-1]) is not None:
            self.sync_action()
            self.record_companion("quota")
            if hasattr(self, "stars"):
                self.stars.open(1)

    def interrupt_chat(self):
        if self.chat_animation_id is not None:
            self.machine.finish_playback(self.chat_animation_id)
            self.chat_animation_id = None

    def accepts_chat_reaction(self):
        state = self.machine.update()
        return (self.gesture is None and not self.dock and
                (state.phase == Phase.IDLE or state.animation_id in (self.ambient_id, self.chat_animation_id)))

    def start_chat_reaction(self, track):
        """Only a previous chat reply may be replaced by a newer reply."""
        if not self.accepts_chat_reaction() or track not in self.pack.tracks:
            return
        if self.chat_animation_id is not None:
            state = self.machine.update()
            if state.animation_id == self.chat_animation_id and self.action == track:
                return
            self.interrupt_chat()
        self.chat_animation_id = self.start_interaction(track, manual=False)

    def start_interaction(self, track, *, manual=True):
        if self.dock or track not in self.pack.tracks:
            return
        self.interrupt_ambient()
        if manual:
            self.interrupt_chat()
        action_id = self.machine.play_interaction(self.pack.tracks[track].ends[-1])
        if action_id is not None:
            self.manual = action_id, track
            self.sync_action()
            if manual:
                self.record_companion("manual", track=track)
            return action_id

    def start_dock(self, side, screen=None):
        screen = screen or self.placement_screen()
        if screen not in QApplication.screens() or side in self.dock_edges(screen):
            return
        self.interrupt_ambient()
        if (side not in self.dock_sides or self.dock or self.gesture is not None
                or self.machine.update().action != Action.IDLE):
            return
        self.interrupt_track = None
        self.life.clear_interrupt()
        if self.life.held:
            self.life.drop()
        self._drag_vx = 0.0
        area = screen.availableGeometry()
        x = area.left() if side == "left" else area.right() - self.width() + 1
        y = max(area.top(), min(self.y(), area.bottom() - self.height() + 1))
        if self.controls:
            self.controls.cancel_restore()
        self.dock = DockPlayback(side, self.now_ms())
        self.dock_screen = screen
        self.sync_focus()
        if hasattr(self, 'stars'):
            self.stars.pending.start(0)
        self.edge_policy.dock(side)
        self.wake()
        self.move(x, y)
        self.remember_position()

    def update_dock(self):
        now = self.now_ms()
        frame = self.dock.sample(self.pack.tracks, now)
        policy = self.edge_policy
        random_paused = self.preferences is not None and not self.preferences.options.random_peek
        stars = getattr(self, "stars", None)
        focus = getattr(getattr(self, "controls", None), "focus_session", None)
        focusing = focus and focus.state.kind == "专注" and focus.alarm.isActive()
        policy.set_quota_active(bool(random_paused or focusing or getattr(stars, "edge_hover", False)
                                     or self.quota_ui.badge.underMouse() or self.quota_ui.detail.isVisible()))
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
            return True
        return False

    def request_peek(self):
        if self.dock and self.gesture is None and not self.quota_ui.detail.isVisible():
            request = self.edge_policy.request_peek()
            if request and self.play_dock_peek(request, self.now_ms()):
                self.record_companion("peek")

    def clear_dock(self, *, remember=True):
        if self.dock:
            self.edge_policy.cancel()
            self.quota_ui.hide()
            self.dock = self.dock_screen = self.dock_phase = None
            self.sync_focus()
            self.life_last_ns = time.perf_counter_ns()
            if not self.closing and hasattr(self, 'stars'):
                self.stars.pending.start(0)
            self.wake()
            self.slide = 0.0
            if remember:
                self.remember_position()

    def dock_edges(self, screen):
        pos = placement.clamp(self.pos(), screen.availableGeometry(), self.size())
        return self.shared_edges(screen, pos + QPoint(self.width()//2, self.height()//2))

    def placement_screen(self):
        screens = QApplication.screens()
        if not screens:
            return None
        if self.dock_screen in screens:
            return self.dock_screen
        return placement.best_screen(self.geometry(), screens) or QApplication.primaryScreen()

    def remember_position(self):
        if (not self.persist_position or self.closing or self.gesture is not None or self.drop_target
                or not self.isVisible() or self.controls.fullscreen_controller.yielded
                or self.controls.pending_restore or self.controls.fullscreen_controller.user_hidden):
            return
        screen = self.placement_screen()
        if screen:
            self.stable_position = placement.capture(screen, self.pos(), self.size(),
                                                     self.dock.side if self.dock else "")
            self.preferences.save_placement(self.stable_position)

    def start_desktop(self):
        hidden = bool(self.persist_position and self.preferences.options.start_hidden and self.controls.tray)
        self.controls.fullscreen_controller.set_user_hidden(hidden)
        saved = self.preferences.placement if self.persist_position else None
        screen = saved.resolve(QApplication.screens()) if saved else None
        if screen:
            self.move(placement.origin(screen.availableGeometry(), self.size(), saved.rx, saved.ry))
            self.stable_position = saved
        elif QApplication.primaryScreen():
            self.move(placement.origin(QApplication.primaryScreen().availableGeometry(), self.size()))
        if hidden:
            self.timer.stop()
            return
        self.show()
        if (screen and saved.dock_side in self.dock_sides
                and saved.dock_side not in self.dock_edges(screen)):
            self.start_dock(saved.dock_side, screen)
        self.remember_position()

    def watch_screen(self, screen, initial=False):
        if screen not in self.watched_screens:
            self.watched_screens.add(screen)
            screen.availableGeometryChanged.connect(self.queue_topology)
            screen.geometryChanged.connect(self.queue_topology)
        if not initial:
            self.queue_topology()

    def unwatch_screen(self, screen):
        if screen in self.watched_screens:
            self.watched_screens.remove(screen)
            screen.availableGeometryChanged.disconnect(self.queue_topology)
            screen.geometryChanged.disconnect(self.queue_topology)

    def queue_topology(self, *_):
        self.topology_timer.start(0)

    def remove_screen(self, screen):
        self.unwatch_screen(screen)
        if self.controls:
            self.controls.screen_removed(screen)
        if screen == self.dock_screen:
            self.clear_dock(remember=False)
        if screen == self.drag_screen:
            self.drag_screen = None
        if self.drop_target and screen == self.drop_target[1]:
            self.drop_target = None
        self.queue_topology()

    def sync_surfaces(self):
        if hasattr(self, "stars"):
            self.stars.place()
        if self.controls:
            self.controls.focus_session.sync()

    def reconcile_screens(self):
        screens = QApplication.screens()
        if self.closing or not screens:
            return  # screenAdded will retry.
        if self.dock and self.dock_screen not in screens:
            self.clear_dock(remember=False)
        screen = self.dock_screen or placement.best_screen(self.geometry(), screens)
        if screen:
            area = screen.availableGeometry()
            pos = placement.clamp(self.pos(), area, self.size())
            if self.dock:
                if self.dock.side in self.dock_edges(screen):
                    self.clear_dock(remember=False)
                else:
                    pos.setX(area.left() if self.dock.side == "left" else
                             max(area.left(), area.right()-self.width()+1))
        else:
            screen = QApplication.primaryScreen() or screens[0]
            pos = placement.origin(screen.availableGeometry(), self.size())
        self.move(pos)
        self.sync_surfaces()
        self.remember_position()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.start_quota()
        elif event.key() in (Qt.Key_L, Qt.Key_R):
            self.start_dock("left" if event.key() == Qt.Key_L else "right")
        elif event.key() == Qt.Key_P:
            self.request_peek()
        elif event.key() == Qt.Key_Q and self.quota_ui:
            self.quota_ui.open()
        elif event.key() == Qt.Key_M and self.controls:
            self.controls.open_companion()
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
        try:
            self.populate_menu(menu)
            menu.exec(event.globalPos())
        finally:
            menu.deleteLater()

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
                screen = self.placement_screen()
                shared = self.dock_edges(screen) if screen else {"left", "right"}
                if "left" in self.dock_sides and "left" not in shared:
                    motion_items.append(lambda: menu.addAction("停靠左侧", lambda: self.start_dock("left")))
                if "right" in self.dock_sides and "right" not in shared:
                    motion_items.append(lambda: menu.addAction("停靠右侧", lambda: self.start_dock("right")))
        add_group(motion_items)

        # Group 3: Companion, chat & settings
        app_items = []
        if self.controls:
            app_items.append(lambda: menu.addAction("陪伴纪念", self.controls.open_companion))
            app_items.append(lambda: menu.addAction("记忆与日记", self.controls.open_book))
            app_items.append(lambda: self.controls.focus_session.add_menu(menu, theme))
            app_items.append(lambda: self.controls.care.add_menu(menu))
            app_items.append(lambda: menu.addAction("猫娘闲聊", self.controls.open_chat))
            app_items.append(lambda: self.controls.appearance_menu(menu))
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

        if self.controls:
            for label, target in self.controls.screen_choices():
                window_items.append(lambda text=label, screen=target: menu.addAction(
                    text, lambda: self.controls.move_to_screen(screen)))

        def request_exit():
            journal.emit("exit_request", source="tray" if from_tray else "menu")
            self.close()

        window_items.append(lambda: menu.addAction("退出桌宠", request_exit))
        add_group(window_items)

    @staticmethod
    def point_fields(point):
        return point.x(), point.y()

    @staticmethod
    def alpha_at(surface, rect, point):
        if surface.isNull() or rect.isEmpty() or not rect.contains(point):
            return 0
        px = int((point.x() - rect.x()) * surface.width() / rect.width())
        py = int((point.y() - rect.y()) * surface.height() / rect.height())
        return surface.pixelColor(px, py).alpha() if surface.valid(px, py) else 0

    def region_at(self, point):
        point = QPointF(point)
        if not self.presented or not self._paint_hit or not QRectF(self.rect()).contains(point):
            return None
        inverse, surface, bounds, regions, opacity = self._paint_hit
        point = inverse.map(point)
        if self.alpha_at(surface, bounds, point) * opacity < 36:
            return None
        if self.dock:
            return "dock" if any(weight and clip.contains(point)
                                 for _, _, clip, _, weight in regions) else None
        candidates = []
        for image, target, clip, geometry, weight in regions:
            if weight and clip.contains(point):
                alpha = self.alpha_at(image, target, point)
                if alpha:
                    candidates.append((alpha * weight, target, geometry))
        candidates.sort(key=lambda candidate: candidate[0], reverse=True)
        for _, target, (bbox, canvas, name, phase) in candidates:
            x, y, w, h = bbox
            x += (point.x() - target.x()) * w / target.width()
            y += (point.y() - target.y()) * h / target.height()
            region = tap_region(x, y, canvas, canvas, name, phase)
            if region:
                return region
        return None

    def _queue_pointer_action(self, action):
        controls = self.controls
        if action == "focus_toggle":
            stage = controls.focus_stage()
            QTimer.singleShot(0, lambda: controls.trigger_quick_action(action, expected_focus=stage))
        else:
            QTimer.singleShot(0, lambda: controls.trigger_quick_action(action))

    def mouseDoubleClickEvent(self, event):
        self._middle_press = None
        if event.button() != Qt.LeftButton or not self.controls or self.preferences.double_click == "none":
            return super().mouseDoubleClickEvent(event)
        if not self.region_at(event.position()):
            event.ignore()
            return
        self._double_tail = True
        event.accept()
        self._queue_pointer_action(self.preferences.double_click)

    def _middle_valid(self, event):
        origin, dock = self._middle_press
        delta = event.globalPosition().toPoint() - origin
        return (self.isVisible() and self.dock is dock
                and delta.manhattanLength() <= QApplication.startDragDistance())

    def mousePressEvent(self, event):
        self._middle_press = None
        if event.button() == Qt.MiddleButton and self.controls and self.preferences.middle_click != "none":
            if (not self.isVisible() or event.buttons() != Qt.MiddleButton
                    or self.gesture is not None or not self.region_at(event.position())):
                event.ignore()
                return
            self._middle_press = event.globalPosition().toPoint(), self.dock
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self._double_tail = False
        if event.button() != Qt.LeftButton:
            return
        region = self.region_at(event.position())
        if (self.dock or self.presented) and not region:
            event.ignore()
            return
        self.dismiss_reaction()
        position = event.globalPosition().toPoint()
        was_interaction = self.machine.update().action == Action.INTERACTION
        gesture = self.machine.press(self.point_fields(position))
        if gesture is None:
            return
        if self.controls:
            self.controls.cancel_restore()
        self.drop_target = None
        self.gesture = gesture
        self.press_region = region
        self.wake()
        self.grab_point = position
        self.origin = self.pos()
        self.drag_screen = QApplication.screenAt(position) or self.screen()
        self.setFocus()
        self.note("press", x=position.x(), y=position.y(), gesture=gesture)
        self.hold_armed_pose = bool(not self.dock and was_interaction and self.presented
                                    and self.presented[0] in INTERACTIONS)
        if not self.dock and not self.hold_armed_pose:
            self.sync_action()
        event.accept()

    def move_toward(self, cursor):
        self.leave_dock_for_drag()
        screen = QApplication.screenAt(cursor) or self.drag_screen or self.screen()
        if not screen:
            return
        area = screen.availableGeometry()
        target = self.origin + cursor - self.grab_point
        shared = self.shared_edges(screen, cursor)
        work = area.left(), area.top(), area.right() + 1, area.bottom() + 1
        xy = clamp_origin(target.x(), target.y(), self.width(), self.height(), work, shared)
        old_x = self.x()
        if sys.platform == "win32" and shared:
            import ctypes
            nx, ny = physical_point(self.screen_spec(screen), xy)
            # A top-left corner in Qt's logical gap cannot be placed via QWidget.move.
            # Keep the native window size, activation and z-order under Qt control.
            if not ctypes.windll.user32.SetWindowPos(int(self.winId()), 0, nx, ny, 0, 0, 0x15):
                self.move(*xy)
        else:
            self.move(*xy)
        dx = max(-120, min(120, self.x() - old_x))
        now_s = time.perf_counter()
        self._drag_vx = max(-1800.0, min(1800.0, dx / max(0.008, now_s - self._drag_vel_time)))
        self._drag_vel_time = now_s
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
        if self._middle_press and (event.buttons() != Qt.MiddleButton or not self._middle_valid(event)):
            self._middle_press = None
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
            shared = self.dock_edges(self.drag_screen)
            for side, edge in (("left", area.left()), ("right", area.right())):
                if side in self.dock_sides and abs(cursor.x() - edge) <= DOCK_TRIGGER_PX and side not in shared:
                    self.drop_target = side, self.drag_screen
                    break
        if self.machine.release(gesture, docking=bool(self.drop_target and hasattr(self,'stars'))):
            self.gesture = None
            self.remember_position()
            self.wake()
            self.hold_armed_pose = False
            self.note("release", x=self.x(), y=self.y(), gesture=gesture)
            if not self.dock:
                if self.press_region != "dock":
                    self.play_tap_feedback(gesture, cursor is not None, self.press_region)
                self.sync_action()

    def play_tap_feedback(self, gesture, accepted, region=None):
        state = self.machine.update()
        self.gesture_policy.on_release(gesture, accepted=accepted, state=state)
        track = self.gesture_policy.take_feedback(state, self.pack.tracks)
        if track and track != "idle":
            stage = resolve_stage(self.companion.snapshot)
            next_tap_count = self.companion.snapshot.interactions.get("tap", 0) + 1
            tuned = tune_tap_feedback(stage.level, track, self.pack.tracks, tap_count=next_tap_count)
            tuned = tap_track(region, tuned, self.pack.tracks)
            duration = self.pack.tracks[tuned].ends[-1]
            if self.machine.set_interaction_duration(state.animation_id, duration):
                self.manual = state.animation_id, tuned
                self.note("tap_feedback", track=tuned, region=region, gesture=gesture, duration_ms=duration)
                self.record_companion("tap", track=tuned)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            valid = self._middle_press and self._middle_valid(event)
            self._middle_press = None
            if valid and not event.buttons() and self.region_at(event.position()):
                self._queue_pointer_action(self.preferences.middle_click)
                event.accept()
            else:
                event.ignore()
            return
        self._middle_press = None
        if event.button() == Qt.LeftButton and self._double_tail:
            self._double_tail = False
            event.accept()
            return
        if event.button() != Qt.LeftButton or self.gesture is None:
            return
        self.finish_gesture(event.globalPosition().toPoint())
        event.accept()

    def event(self, event):
        if event.type() in (QEvent.Leave, QEvent.Hide, QEvent.UngrabMouse):
            self._middle_press = None
        if event.type() == QEvent.UngrabMouse:
            self.finish_gesture()
        return super().event(event)

    def closeEvent(self, event):
        self.remember_position()
        self.closing = True
        if self.stable_position and self.persist_position:
            self.preferences.save_placement(self.stable_position)
        if self.controls:
            self.controls.focus_session.close()
        if hasattr(self, "stars"):
            self.stars.close()
        journal.emit("window_close")
        self.timer.stop()
        self.costume_timer.stop()
        self.clear_dock()
        self.topology_timer.stop()
        app = QApplication.instance()
        app.screenRemoved.disconnect(self.remove_screen)
        app.screenAdded.disconnect(self.watch_screen)
        for screen in tuple(self.watched_screens):
            self.unwatch_screen(screen)
        if self._quota_ui is not None:
            panel, self._quota_ui = self._quota_ui, None
            for widget in (panel.badge, panel.detail):
                widget.removeEventFilter(self)
                widget.close()
                widget.deleteLater()
        if self.quota_client:
            self.quota_client.close()
        if self.controls:
            self.controls.close()
            if self.controls.tray:
                QApplication.instance().quit()
        self.buffer.close()
        self._classic_parts = None
        super().closeEvent(event)
        self.deleteLater()


def start_interactive_instance(profile):
    from instance_guard import Instance, LaunchResult

    try:
        instance = Instance(profile)
        result = instance.start()
    except OSError as exc:
        journal.emit("instance_start_failed", kind=type(exc).__name__)
        QMessageBox.warning(None, TITLE, "无法建立桌宠启动通道，请检查配置目录权限后再试。")
        return None, 1
    if result is LaunchResult.PRIMARY:
        return instance, None
    notified = result is LaunchResult.ACTIVATED
    journal.emit("already_running", notified=notified)
    if not notified:
        QMessageBox.warning(None, TITLE, "已有桌宠在运行，但暂时无法唤醒。请从系统托盘打开，或关闭原实例后再试。")
    return None, 0 if notified else 1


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
    checks.add_argument("--wardrobe-report", type=Path, help="Exercise every costume on a native window")
    checks.add_argument("--wardrobe-trial", type=Path, help="Isolated two-hour wardrobe soak")
    parser.add_argument("--trial-seconds", type=int, choices=(3600, 7200), default=7200)
    args = parser.parse_args()
    if args.wardrobe_report or args.wardrobe_trial:
        if not args.preferences or args.preferences.exists():
            parser.error("wardrobe check requires a fresh isolated preferences path")
        args.demo_quota = True
    if args.pack is None:
        parser.error("a motion pack is required when running from source")
    if args.diagnostics:
        journal.path = args.diagnostics
        journal.start()
    app = instance = None
    if not (args.self_test_report or args.startup_report or args.playback_report):
        app = QApplication(sys.argv[:1])
        instance, exit_code = start_interactive_instance(Preferences(args.preferences).path)
        if exit_code is not None:
            return exit_code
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
    if app is None:
        app = QApplication(sys.argv[:1])
    from star_card_style import tray_icon
    app.setApplicationName("Antigravity Pet")
    app.setApplicationVersion(VERSION)
    app.setWindowIcon(tray_icon())
    app.commitDataRequest.connect(lambda manager: journal.emit("session_end_request"))
    app.aboutToQuit.connect(lambda: journal.emit("about_to_quit"))
    widget = Pet(pack, args.trace, entries, live_quota=not (args.demo_quota or args.playback_report),
                 history_path=args.quota_history, preferences=Preferences(args.preferences),
                 allow_hotkeys=not (args.startup_report or args.playback_report
                                    or args.wardrobe_report or args.wardrobe_trial),
                 persist_position=not (args.startup_report or args.playback_report
                                       or args.wardrobe_report or args.wardrobe_trial))
    if args.wardrobe_trial:
        from wardrobe_trial import run
        return run(widget, args.wardrobe_trial, seconds=args.trial_seconds)
    if args.wardrobe_report:
        from wardrobe_check import run
        return run(widget, args.wardrobe_report)
    if args.playback_report:
        widget.ambient_enabled = False
        if widget.controls:
            widget.controls.fullscreen_timer.stop()
        from playback_check import run
        return run(widget, args.playback_report)
    if not args.startup_report and widget.has_quota:
        from star_controller import StarController
        widget.stars = StarController(widget, demo=args.demo_quota)
    if args.startup_report:
        widget.startup_report = args.startup_report
        if widget.controls:
            widget.controls.fullscreen_timer.stop()
        widget.setAttribute(Qt.WA_ShowWithoutActivating)
        widget.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    app.setQuitOnLastWindowClosed(widget.controls.tray is None)
    widget.start_desktop()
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




"""Real star surfaces and packaged costumes, with a deterministic playback clock."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QSystemTrayIcon

from companion_dialog import ResetConfirmDialog
from dock_playback import SLIDE_MS
from drag_position import shared_sides
from motion import MotionPack
from pet_preferences import COSTUMES, Preferences
from pet_v01 import Pet
from transitions import PoseEntries
from star_controller import StarController, dock_ring
from wardrobe import wear

ASSETS = Path(__file__).resolve().parents[1] / "out/v184-final/package/AntigravityPet/assets"


class RingTests(unittest.TestCase):
    def test_ring_sides_and_limits(self):
        for side in ("left", "right"):
            for height, y, expected in ((600, 0, 264), (600, 344, 282), (260, 0, 100)):
                area = QRect(-900, 0, 600, height)
                pet = QRect(-900 if side == "left" else -556, y, 256, 256)
                ring = dock_ring(area, pet, side)[0]
                self.assertTrue(area.contains(ring))
                self.assertFalse(ring.intersects(pet))
                self.assertEqual(ring.y(), expected)
                self.assertEqual(dock_ring(pet, pet, side), {})

    def test_mixed_dpi_shared_edge(self):
        screens = [(-1920, -100, 1280, 720, 1.5), (0, 0, 1536, 864, 1.25)]
        self.assertIn("right", shared_sides(screens[0], screens, (-641, 100)))
        self.assertIn("left", shared_sides(screens[1], screens, (1, 100)))
        self.assertNotIn("right", shared_sides(screens[0], screens, (-641, -90)))


@unittest.skipUnless((ASSETS / "index.json").exists(), "requires local wardrobe assets")
class DockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
            entries = PoseEntries(ASSETS/"index.json", ASSETS/"pose-transitions.json")
            p = self.p = Pet(MotionPack(ASSETS), entries=entries,
                             preferences=Preferences(Path(temp.name)/"prefs.ini"))
        self.addCleanup(p.close)
        p.controls.fullscreen_timer.stop()
        p.stars = StarController(p, demo=True)
        p.ambient_enabled = False
        p.show()
        self.now = p.now_ms()
        p.now_ms = p.edge_policy._clock = p.machine._clock = lambda: self.now

    def frame(self, now, phase, index):
        p = self.p
        self.now = now
        for _ in range(60):
            p.update_frame()
            if p.frame and p.frame[:2] == (p.action, index):
                break
            # Let the Python decoder thread finish independent of Qt's event loop.
            for job in tuple(p.buffer.jobs.values()):
                job.result(timeout=2)
        self.assertEqual((p.dock_phase, p.frame[:2]), (phase, (p.action, index)))
        p.grab()
        self.assertIsNotNone(p._paint_hit)
        self.assertFalse(p.quota_ui.badge.isVisible())
        self.assertIsNone(p.region_at(QPoint(1, 1)))
        with patch("pet_v01.tap_region", side_effect=AssertionError):
            hit = next((point for y in range(2, p.height(), 5) for x in range(2, p.width(), 5)
                        if p.region_at(point := QPoint(x, y)) == "dock"), None)
        self.assertIsNotNone(hit, (p.costume, phase, index))
        return hit

    def dock(self, side="left"):
        p = self.p
        p.start_dock(side)
        p.stars.place()
        start = self.now + SLIDE_MS
        ends = p.pack.tracks["edge_enter_" + side].ends
        self.frame(start + ends[9], "enter", 10)
        return self.frame(start + ends[-1], "rest", 20)

    def test_all_costumes_manual_and_random(self):
        p = self.p
        for i, key in enumerate(COSTUMES):
            with self.subTest(costume=key):
                p.clear_dock()
                self.assertTrue(wear(p, key, True))
                side = ("left", "right")[i % 2]
                p.preferences.options = replace(p.preferences.options, random_peek=False)
                self.dock(side)
                self.assertIsNone(p.edge_policy.due_at_ms)
                p.request_peek()
                p.request_peek()
                self.assertEqual(p.companion.snapshot.interactions["peek"], i + 1)
                p.preferences.options = replace(p.preferences.options, random_peek=True)
                ends = p.pack.tracks["edge_peek_" + side].ends
                for manual in (True, False):
                    if not manual:
                        self.now = p.edge_policy.due_at_ms
                        p.update_frame()
                    start = p.dock.peek_started
                    self.frame(start + ends[38], "peek", 39)
                    self.frame(start + ends[76], "return", 77)
                    self.frame(start + ends[-1], "rest", 20)
                p.clear_dock()

    def test_hover_focus_and_screen_removal(self):
        p = self.p
        self.dock()
        hub = p.stars
        session = p.controls.focus_session
        hub.eventFilter(hub.edge_button, QEvent(QEvent.Enter))
        p.update_frame()
        self.assertIsNone(p.edge_policy.due_at_ms)
        self.now += 30000
        hub.eventFilter(hub.edge_button, QEvent(QEvent.Leave))
        p.update_frame()
        self.assertGreater(p.edge_policy.due_at_ms, self.now)
        session.command(session.state.start_custom, 5)
        p.update_frame()
        self.assertIsNone(p.edge_policy.due_at_ms)
        session.command(session.state.toggle)
        p.update_frame()
        self.assertGreater(p.edge_policy.due_at_ms, self.now)
        p.remove_screen(p.dock_screen)
        self.assertIsNone(p.dock)

    def test_drag_without_ring_and_lost_grab(self):
        p = self.p
        p.preferences.options = replace(p.preferences.options, show_capsule=False)
        hit = self.dock()
        self.assertFalse(p.stars.windows[0].isVisible())
        QTest.mousePress(p, Qt.LeftButton, pos=QPoint(1, 1))
        self.assertIsNone(p.gesture)
        QTest.mouseClick(p, Qt.LeftButton, pos=hit)
        self.assertIsNotNone(p.dock)
        self.assertFalse(p.companion.snapshot.interactions.get("tap"))
        p.request_peek()
        QTest.mousePress(p, Qt.LeftButton, pos=hit)
        QTest.mouseMove(p, hit + QPoint(60, 0))
        self.assertIsNone(p.dock)
        self.app.sendEvent(p, QEvent(QEvent.UngrabMouse))
        self.assertIsNone(p.gesture)

    def test_ring_click_and_drag(self):
        p = self.p
        self.dock()
        edge = p.stars.edge_button
        QTest.mousePress(edge, Qt.LeftButton, pos=QPoint(10, 10))
        QTest.mouseRelease(edge, Qt.LeftButton, pos=QPoint(48, 25))
        self.assertIsNone(p.dock)
        self.assertFalse(p.stars.order)
        self.dock()
        QTest.mouseClick(edge, Qt.LeftButton)
        self.assertIsNone(p.dock)
        self.assertTrue(p.stars.order)

    def test_hold_then_release_at_shared_edge(self):
        p = self.p
        hit = self.dock()
        QTest.mousePress(p, Qt.LeftButton, pos=hit)
        self.now += 181
        p.update_frame()
        self.assertIsNone(p.dock)
        with patch.object(p, "shared_edges", return_value={"left"}):
            p.finish_gesture(p.drag_screen.availableGeometry().topLeft())
        self.assertIsNone(p.drop_target)

    def test_independent_reset(self):
        p = self.p
        s = p.controls.focus_session
        p.controls.open_companion()
        overview = p.controls.companion
        font = overview.font()
        font.setPointSize(16)
        overview.setFont(font)
        self.app.processEvents()
        self.assertEqual(overview.width(), 520)
        self.assertFalse(overview.focus_stats.geometry().intersects(overview.clear_focus.geometry()))
        self.assertLess(overview.clear_focus.geometry().right(), overview.clear_focus.parent().width())
        s.command(s.state.start_custom, 5)
        s.state.deadline = s.state.clock()
        s.command(s.state.cancel)
        self.assertIn("累计专注 1 轮", overview.focus_stats.text())
        with patch.object(ResetConfirmDialog, "exec", return_value=QDialog.Accepted):
            overview.confirm_reset()
        self.assertEqual(s.store.data["total_minutes"], 5)
        with patch.object(ResetConfirmDialog, "exec", return_value=QDialog.Rejected):
            overview.confirm_focus_reset()
        self.assertEqual(s.store.data["total_sessions"], 1)
        with patch.object(ResetConfirmDialog, "exec", return_value=QDialog.Accepted):
            overview.confirm_focus_reset()
        self.assertEqual(s.store.data["total_sessions"], 0)
        self.assertEqual(s.state.completed, 0)

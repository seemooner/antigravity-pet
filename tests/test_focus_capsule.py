import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QWidget

from focus_capsule import position
from focus_session import FocusSession, FocusCustomDialog


class CapsuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        p = self.pet = QWidget()
        p.setGeometry(220, 210, 180, 180)
        p.wake = Mock()
        p.show()
        self.addCleanup(p.close)
        options = SimpleNamespace(always_on_top=False, theme="dark")
        self.s = FocusSession(SimpleNamespace(pet=p, tray=None,
                              preferences=SimpleNamespace(options=options)))
        self.addCleanup(self.s.close)
        self.s.notify = Mock()
        self.now = 0
        self.t = self.s.state
        self.t.clock = lambda: self.now
        self.s.command(self.t.start_custom, 120, 7)
        self.cap = self.s.capsule
        self.app.processEvents()

    def test_race_and_pause_across_midnight(self):
        s, t = self.s, self.t
        old = t.generation
        self.now = 100.5
        s.command(t.toggle)
        self.assertAlmostEqual(self.cap.progress, 100.5 / 7200)
        self.now += 86400
        s.command(t.toggle)
        self.now = t.deadline + 10
        s.wall = lambda: datetime(2026, 12, 31, 0, 0, 5).timestamp()
        s.store.today = lambda: datetime(2026, 12, 31).date()
        s.command(t.toggle, generation=old)
        self.assertEqual(s.store.data["daily"]["2026-12-30"]["minutes"], 120)
        self.assertIn("0 轮", s.store.summary()[0])
        s.command(t.cancel, generation=old)
        self.assertEqual((t.kind, t.remaining()), ("休息", 420))
        s.notify.assert_called_once_with("专注")
        self.assertEqual(self.cap.progress, 0)

    def test_pressed_before_timeout_released_after(self):
        QTest.mousePress(self.cap.stop, Qt.LeftButton)
        self.now = self.t.deadline
        self.s.advance()
        QTest.mouseRelease(self.cap.stop, Qt.LeftButton)
        self.assertEqual(self.t.kind, "休息")

    def test_drag_out_and_back_across_phase_change_ignores_stale_press(self):
        from PySide6.QtCore import QEvent, QPoint

        for name in ("pause", "stop"):
            with self.subTest(button=name):
                self.s.command(self.t.cancel)
                self.s.command(self.t.start_custom, 10, 5)
                self.app.processEvents()
                button = getattr(self.cap, name)
                inside = button.rect().center()
                outside = QPoint(-40, -40)
                QTest.mousePress(button, Qt.LeftButton, pos=inside)
                QTest.mouseMove(button, outside)
                self.now = self.t.deadline
                self.s.advance()
                self.assertEqual(self.t.kind, "休息")
                self.assertIsNotNone(self.t.deadline)
                # Re-entering while holding left button fires Qt pressed again, but must not relatch.
                QTest.mouseMove(button, inside)
                QTest.mouseRelease(button, Qt.LeftButton, pos=inside)
                self.assertEqual(self.t.kind, "休息")
                self.assertIsNotNone(self.t.deadline)
                # Same-phase press and release still works normally.
                QTest.mousePress(button, Qt.LeftButton, pos=inside)
                QTest.mouseRelease(button, Qt.LeftButton, pos=inside)
                if name == "pause":
                    self.assertIsNone(self.t.deadline)
                else:
                    self.assertIsNone(self.t.kind)

        # UngrabMouse or Hide invalidates an active press, and subsequent clicks still work.
        self.s.command(self.t.cancel)
        self.s.command(self.t.start_custom, 10, 5)
        self.app.processEvents()
        inside = self.cap.stop.rect().center()
        QTest.mousePress(self.cap.stop, Qt.LeftButton, pos=inside)
        QApplication.sendEvent(self.cap.stop, QEvent(QEvent.UngrabMouse))
        QTest.mouseRelease(self.cap.stop, Qt.LeftButton, pos=inside)
        self.assertEqual(self.t.kind, "专注")
        QTest.mousePress(self.cap.stop, Qt.LeftButton, pos=inside)
        self.cap.hide()
        self.cap.show()
        self.cap.stop.click()
        self.assertIsNone(self.t.kind)

    def test_start_command_reads_clock_once(self):
        self.s.command(self.t.cancel)
        reads = []

        def advancing_clock():
            val = 1000 + len(reads) * 10
            reads.append(val)
            return val

        self.t.clock = advancing_clock
        self.s.command(self.t.start, "专注", 15)
        self.assertEqual(reads[0], 1000)
        self.assertEqual(self.t.deadline, 1000 + 15 * 60)
        self.assertEqual(self.s.alarm.interval(), 15 * 60 * 1000)
        self.s.command(self.t.cancel)
        reads.clear()
        self.s.command(self.t.start_custom, 20, 5)
        self.assertEqual(reads[0], 1000)
        self.assertEqual(self.t.deadline, 1000 + 20 * 60)
        self.assertEqual(self.s.alarm.interval(), 20 * 60 * 1000)

    def test_alarm_cancel_menu_and_failed_write(self):
        t, s = self.t, self.s
        s.command(t.cancel)
        self.assertEqual(t.completed, 0)
        for late in (0, 299, 300, 301):
            s.command(t.start_custom, 5, 1)
            self.now = t.deadline + late
            with patch.object(s.store, "_save", return_value=False):
                s.command(t.cancel)
                s.advance()
            self.assertIsNone(t.kind)
        self.assertEqual(s.store.data["total_sessions"], 2)
        self.assertEqual(t.focus_minutes, 10)
        s.notify.assert_not_called()
        s.command(t.start_custom, 5)
        self.now = t.deadline
        root = QMenu()
        s.add_menu(root, "dark")
        self.assertEqual(t.completed, 3)
        s.advance()
        self.assertEqual(s.store.data["total_minutes"], 15)

    def test_timer_lifecycle_theme_and_obstacles(self):
        c = self.cap
        self.assertEqual(c.clock.text(), "120:00")
        self.assertTrue(c.isVisible() and c.tick.isActive())
        for button in (c.pause, c.stop):
            self.assertEqual(button.focusPolicy(), Qt.NoFocus)
            self.assertTrue(button.accessibleName() and button.toolTip())
        c.pause.click()
        self.assertFalse(c.tick.isActive() or self.s.alarm.isActive())
        c.pause.click()
        self.pet.hide()
        self.assertTrue(self.s.alarm.isActive())
        self.assertFalse(c.tick.isActive())
        self.pet.show()
        self.pet.costume_accent = ("#123456", "#654321")
        self.s.controls.preferences.options.theme = "light"
        star, bubble = QWidget(), QWidget()
        self.addCleanup(star.close)
        self.addCleanup(bubble.close)
        self.pet.stars = SimpleNamespace(windows={0: star})
        self.pet.reaction_bubble = bubble
        self.s.sync()
        self.assertEqual(c.colors[-1], "#654321")
        self.assertTrue(c.tick.isActive())
        for widget in (star, bubble):
            widget.setGeometry(c.geometry())
            widget.show()
            QTest.qWait(15)
            self.assertFalse(c.geometry().intersects(widget.frameGeometry()))
        star.setGeometry(self.pet.screen().availableGeometry())
        QTest.qWait(15)
        self.assertFalse(c.isVisible() or c.tick.isActive())
        star.hide()
        QTest.qWait(15)
        self.assertTrue(c.isVisible())
        self.s.close()
        self.assertFalse(c.pending.isActive() or c.tick.isActive() or self.s.alarm.isActive())

    def test_negative_origin(self):
        for scale in (1, 1.25, 1.5, 2):
            area = QRect(-1920, -300, int(1920 / scale), int(1080 / scale))
            pet = QRect(-1920, -300, 320, 320)
            blocks = [QRect(-1920, 20, 400, 64), QRect(-1600, -300, 250, 360)]
            rect = position(area, pet, QSize(240, 50), blocks)
            self.assertTrue(area.contains(rect))
            self.assertFalse(any(rect.intersects(b) for b in [pet, *blocks]))
        self.assertIsNone(position(pet, pet, QSize(240, 50)))

    def test_menu_action_from_previous_phase(self):
        root = QMenu()
        self.s.add_menu(root, "dark")
        parent = root.actions()[0]
        action = next(a for a in parent.menu().actions() if a.text() == "结束本轮")
        self.now = self.t.deadline
        self.s.advance()
        action.trigger()
        self.assertEqual(self.t.kind, "休息")

    def test_hidden_timeout_and_fullscreen(self):
        self.s.controls.fullscreen_controller = SimpleNamespace(yielded=True)
        self.s.sync()
        self.assertFalse(self.cap.isVisible() or self.cap.tick.isActive())
        self.assertTrue(self.s.alarm.isActive())
        self.pet.hide()
        self.now = self.t.deadline
        self.s.alarm.timeout.emit()
        self.assertEqual(self.t.completed, 1)
        self.assertFalse(self.cap.isVisible() or self.cap.tick.isActive())
        self.s.controls.fullscreen_controller.yielded = False
        self.pet.show()
        QTest.qWait(20)
        self.assertTrue(self.cap.tick.isActive())
        self.assertEqual(self.cap.clock.text(), "07:00")

    def test_dialog_keys(self):
        for key, result in ((Qt.Key_Return, QDialog.Accepted), (Qt.Key_Escape, QDialog.Rejected)):
            d = FocusCustomDialog(self.pet, "light")
            d.show()
            QTest.keyClick(d.focus, key)
            self.assertFalse(d.isVisible())
            self.assertEqual(d.result(), result)
            d.deleteLater()

from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from companion_calendar import calendar_window
from companion_dialog import CompanionDialog
from companion_state import CompanionStore, DAILY_POINT_CAP, empty_snapshot


class CalendarWindowTests(unittest.TestCase):
    def test_empty_and_leap_day(self):
        view = calendar_window(empty_snapshot(), date(2024, 3, 1))
        self.assertEqual(len(view.days), 28)
        self.assertEqual(view.days[-2], date(2024, 2, 29))
        self.assertFalse(view.active)
        self.assertEqual(view.today_points, 0)

    def test_year_boundary_and_exclusions(self):
        today = date(2027, 1, 1)
        store = CompanionStore()
        for offset in (-28, -27, -1, 0, 1):
            store.record_presence((today + timedelta(days=offset)).isoformat())
        view = calendar_window(store.snapshot, today)
        self.assertEqual(view.days[0], date(2026, 12, 5))
        self.assertEqual(view.active, {view.days[0], date(2026, 12, 31), today})
        self.assertEqual(view.today_points, 0)

    def test_daily_cap_and_rollover(self):
        store = CompanionStore()
        for _ in range(20):
            store.record_interaction("tap", "2026-12-31")
        self.assertEqual(calendar_window(store.snapshot, date(2026, 12, 31)).today_points, DAILY_POINT_CAP)
        view = calendar_window(store.snapshot, date(2027, 1, 1))
        self.assertEqual(view.today_points, 0)
        self.assertEqual(len(view.active), 1)


class CalendarDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state.json"
        self.pet = QWidget()
        self.pet.preferences = SimpleNamespace(options=SimpleNamespace(theme="dark"))
        self.pet.companion = CompanionStore(self.path)
        self.today = date(2026, 12, 31)
        self.pet.companion.record_presence(self.today.isoformat())
        self.dialog = CompanionDialog(self.pet)
        self.addCleanup(self.pet.close)
        self.addCleanup(self.dialog.close)
        self.calendar = self.dialog.calendar
        self.calendar.today = lambda: self.today
        self.dialog.show()
        self.app.processEvents()

    def test_keyboard_switch_is_read_only(self):
        content = self.path.read_bytes()
        self.assertFalse(self.calendar.clock.isActive())
        self.dialog.tabs.setFocus()
        QTest.keyClick(self.dialog.tabs, Qt.Key_Right)
        self.assertTrue(self.calendar.isVisible())
        self.assertTrue(self.calendar.clock.isActive())
        self.assertIn("2026-12-31", self.calendar.cells[-1].accessibleName())
        QTest.keyClick(self.dialog.tabs, Qt.Key_Left)
        self.assertFalse(self.calendar.clock.isActive())
        self.assertIn("已点亮", self.dialog.milestone_count.text())
        self.assertEqual(self.path.read_bytes(), content)

    def test_midnight_interaction_reset_and_hide(self):
        self.dialog.tabs.setCurrentIndex(1)
        self.today = date(2027, 1, 1)
        self.calendar.clock.timeout.emit()
        self.assertIn("2026-12-31", self.calendar.cells[-2].toolTip())
        self.assertIn("暂无记录", self.calendar.cells[-1].accessibleName())
        self.assertIn("今日陪伴值 0 / 20", self.calendar.summary.text())
        self.pet.companion.record_interaction("tap", self.today.isoformat())
        self.dialog.refresh()
        self.assertIn("相伴 2 天", self.calendar.summary.text())
        self.assertIn("今日陪伴值 8 / 20", self.calendar.summary.text())
        self.pet.companion.reset()
        self.dialog.refresh()
        self.assertIn("相伴 0 天", self.calendar.summary.text())
        self.dialog.hide()
        self.assertFalse(self.calendar.clock.isActive())

    def test_both_themes_and_bounds(self):
        for theme in ("dark", "light"):
            self.dialog.apply_theme(theme)
            self.dialog.refresh()
            initial = self.dialog.size()
            self.dialog.tabs.setCurrentIndex(1)
            self.app.processEvents()
            self.assertEqual(self.dialog.size(), initial)
            self.assertEqual(self.calendar.theme, theme)
            for label in [*self.calendar.weekdays, *self.calendar.cells, self.calendar.summary]:
                pos = label.mapTo(self.dialog, QPoint())
                self.assertTrue(self.dialog.rect().contains(label.rect().translated(pos)))
                self.assertTrue(self.calendar.rect().contains(label.geometry()))
                self.assertGreaterEqual(label.width(), label.fontMetrics().horizontalAdvance(label.text()))
                self.assertGreaterEqual(label.height(), label.fontMetrics().height())
            self.dialog.tabs.setCurrentIndex(0)

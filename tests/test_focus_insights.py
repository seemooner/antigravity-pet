import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import QSettings

from companion_dialog import CompanionDialog
from companion_state import CompanionStore
from focus_store import FocusStore
from focus_session import FocusSession
from pet_preferences import Preferences


class Insights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pet = self.pet = QWidget()
        self.addCleanup(pet.close)
        pet.preferences = self.prefs = Preferences(Path(tmp.name) / "settings.ini")
        pet.companion = CompanionStore(Path(tmp.name) / "state.json")
        pet.controls = SimpleNamespace(pet=pet, preferences=self.prefs, tray=None)
        pet.controls.focus_session = self.session = FocusSession(pet.controls)
        self.addCleanup(self.session.close)

    def test_window_and_streak(self):
        today = date(2024, 3, 1)
        store = FocusStore(today=Mock(return_value=today))
        for i in range(1, 92):
            store.data["daily"][(today - timedelta(days=i)).isoformat()] = dict(minutes=15, sessions=1)
        rows = store.window(90)
        store.today.assert_called_once()
        self.assertEqual((len(rows), rows[0][0], rows[-2][0]), (90, date(2023, 12, 3), date(2024, 2, 29)))
        self.assertEqual(store.streak(), (89, 89, False))
        self.assertEqual(store.streak(25), (0, 0, False))
        store.record(today, 25)
        self.assertEqual(store.streak(25), (1, 1, True))
        store.read_failed = True
        self.assertEqual(store.window(28), [])
        self.assertEqual(store.streak(), (0, 0, False))
        with self.assertRaises(ValueError):
            store.window(91)

    def test_goal_once_and_failed_write(self):
        s = self.session
        s.notify = Mock()
        s.schedule = Mock()
        self.assertTrue(self.prefs.save_focus_goal(25))
        self.assertEqual(Preferences(self.prefs.path).focus_goal, 25)
        def finish():
            s.state.start("专注", 25, now=s.state.clock() - 1500)
            s.advance()
        with patch.object(s.store, "_save", return_value=False):
            finish()
        finish()
        self.assertIsNone(s.celebrated_day)
        s.store.reset()
        finish()
        s.notify.assert_called_with("专注", goal_reached=True)
        s.store.reset()
        self.prefs.save_focus_goal(45)
        finish()
        finish()
        s.notify.assert_called_with("专注")

    def test_celebration_respects_mute_and_night(self):
        from datetime import datetime
        from action_state import Phase
        pet = Mock(closing=False, dock=None, gesture=None, _quota_ui=None)
        pet.machine.update.return_value.phase = Phase.IDLE
        pet.pack.tracks = {}
        pet.personal.names.owner = ""
        pet.reaction_bubble.isVisible.return_value = False
        s = Mock(pet=pet)
        s.controls.fullscreen_controller.yielded = False
        s.controls.care.plan.clock.return_value = 10
        for hour, mute, expected in [(23, 0, False), (6, 20, False), (6, 0, True)]:
            s.wall.return_value = datetime(2026, 1, 1, hour).timestamp()
            s.controls.care.plan.mute_until = mute
            FocusSession.notify(s, "专注", goal_reached=True)
            self.assertEqual("目标达成" in pet.reaction_bubble.present.call_args.args[0], expected)

    def test_geometry_and_goal_rollback(self):
        store = self.session.store
        store.data["daily"][store.today().isoformat()] = dict(minutes=123456789012, sessions=123456789012)
        store.data.update(total_sessions=123456789012, total_minutes=123456789012)
        self.prefs.save_focus_goal(120)
        d = CompanionDialog(self.pet)
        self.addCleanup(d.close)
        d.open_current()
        for tab in range(3):
            d.tabs.setCurrentIndex(tab)
            self.app.processEvents()
            self.assertLess(d.tabs.tabRect(2).right(), d.tabs.width())
            self.assertGreaterEqual(d.milestone_count.width(), d.milestone_count.sizeHint().width())
        self.assertGreaterEqual(d.focus_stats.height(), d.focus_stats.heightForWidth(d.focus_stats.width()))
        h = d.heatmap
        for index, count in enumerate((28, 90)):
            h.span.setCurrentIndex(index)
            self.app.processEvents()
            self.assertEqual(d.width(), 520)
            self.assertLessEqual(d.tabs.tabRect(2).right(), d.tabs.width() - 1)
            self.assertGreaterEqual(h.summary.width(), h.summary.sizeHint().width())
            self.assertGreaterEqual(d.height(), d.minimumSizeHint().height())
            self.assertEqual(sum(c.isVisible() for c in h.cells), count)
            self.assertTrue(all(h.rect().contains(c.geometry()) for c in h.cells[:count]))
        with patch.object(QSettings, "status", return_value=QSettings.AccessError):
            h.save(1)
        self.assertTrue(h.notice.isVisible())
        self.assertEqual(Preferences(self.prefs.path).focus_goal, 120)
        self.assertEqual(h.goal.currentData(), 120)
        store.read_failed = True
        d.refresh_focus()
        self.assertEqual(h.summary.text(), "专注记录不可用")

    def test_refresh_reads_today_once_across_midnight(self):
        from datetime import date, timedelta
        from focus_heatmap import FocusHeatmap

        base = date(2026, 3, 1)
        calls = []

        def advancing_today():
            val = base + timedelta(days=len(calls))
            calls.append(val)
            return val

        store = self.session.store
        store.today = advancing_today
        store.data["daily"][base.isoformat()] = dict(sessions=1, minutes=30)
        h = FocusHeatmap(store, self.prefs)
        self.addCleanup(h.close)
        calls.clear()
        h.refresh()
        self.assertEqual(len(calls), 1)
        self.assertIn("今日 30 分钟", h.summary.text())
        self.assertIn("连续 1 天", h.summary.text())
        self.assertIn(base.isoformat(), h.cells[27].toolTip())

from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QMenu

from pet_preferences import Preferences
from test_placement import PetFixture


class PointerTests(PetFixture):
    def setUp(self):
        super().setUp()
        self.pet.start_desktop()
        self.pet.dock_edges = Mock(return_value=())
        self.pet.region_at = Mock(return_value="body")
        self.controls = self.pet.controls
        self.action = Mock()
        self.controls.trigger_quick_action = self.action

    def send(self, kind, button, buttons=Qt.NoButton, x=40):
        pos = QPointF(x, 40)
        event = QMouseEvent(kind, pos, pos, button, buttons, Qt.NoModifier)
        self.app.sendEvent(self.pet, event)
        return event.isAccepted()

    def test_double(self):
        self.prefs.double_click = "chat"
        for dock in (True, False):
            if dock:
                self.pet.start_dock("left")
                self.assertIsNotNone(self.pet.dock)
            else:
                self.pet.clear_dock()
            with patch.object(self.pet, "play_tap_feedback") as tap:
                self.send(QEvent.MouseButtonPress, Qt.LeftButton, Qt.LeftButton)
                self.send(QEvent.MouseButtonRelease, Qt.LeftButton)
                self.send(QEvent.MouseButtonDblClick, Qt.LeftButton, Qt.LeftButton)
                self.send(QEvent.MouseButtonRelease, Qt.LeftButton)
                self.assertIsNone(self.pet.gesture)
                self.assertEqual(tap.call_count, int(not dock))
                self.action.assert_not_called()
                self.app.processEvents()
                self.action.assert_called_once_with("chat")
                self.action.reset_mock()
        self.pet.region_at.return_value = None
        self.assertFalse(self.send(QEvent.MouseButtonDblClick, Qt.LeftButton, Qt.LeftButton))

    def test_middle(self):
        self.prefs.middle_click = "quota"
        mid = Qt.MiddleButton
        for cancel in (QEvent.Leave, QEvent.UngrabMouse, QEvent.Hide, "drag", "mixed", "dock", "alpha"):
            self.send(QEvent.MouseButtonPress, mid, mid)
            if cancel == "drag":
                self.send(QEvent.MouseMove, Qt.NoButton, mid, 90)
            elif cancel == "mixed":
                self.send(QEvent.MouseButtonPress, Qt.RightButton, mid | Qt.RightButton)
            elif cancel == "dock":
                self.pet.start_dock("left")
            elif cancel == QEvent.Hide:
                self.pet.hide()
                self.pet.show()
            elif cancel == "alpha":
                self.pet.region_at.return_value = None
            else:
                self.app.sendEvent(self.pet, QEvent(cancel))
            self.assertFalse(self.send(QEvent.MouseButtonRelease, mid))
        self.assertFalse(self.send(QEvent.MouseButtonPress, mid, mid))
        self.pet.region_at.return_value = "dock"
        self.send(QEvent.MouseButtonPress, mid, mid)
        self.send(QEvent.MouseButtonRelease, mid)
        self.app.processEvents()
        self.action.assert_called_once_with("quota")

    def test_wardrobe_busy(self):
        menu = QMenu()
        self.controls.appearance_menu(menu)
        with patch("wardrobe.Wardrobe") as dialog:
            self.controls.open_wardrobe()
            appearance = next(a for a in menu.actions() if a.text() == "外观").menu()
            self.assertEqual(appearance.actions()[0].text(), "星穹衣橱…")
            appearance.actions()[0].trigger()
            dialog.return_value.exec.side_effect = self.controls.open_wardrobe
            self.app.processEvents()
            dialog.assert_called_once()
            self.assertFalse(self.controls._wardrobe_open)

    def test_persistence(self):
        self.assertFalse(self.prefs.save_interaction("middle_click", "invalid"))
        self.assertTrue(self.prefs.save_interaction("double_click", "chat"))
        self.assertEqual(Preferences(self.prefs.path).double_click, "chat")

    def test_focus_toggle_stale_stage(self):
        del self.controls.trigger_quick_action
        session = self.controls.focus_session
        now = [100.0]
        session.state.clock = lambda: now[0]
        session.notify = Mock()

        # Paired focus settles into rest before the queued double-click fires.
        self.prefs.double_click = "focus_toggle"
        self.assertTrue(session.state.start("专注", 25, paired=True, now=now[0]))
        self.send(QEvent.MouseButtonDblClick, Qt.LeftButton, Qt.LeftButton)
        self.send(QEvent.MouseButtonRelease, Qt.LeftButton)
        now[0] += 25 * 60 + 1
        session.advance()
        self.assertEqual(session.state.kind, "休息")
        self.assertIsNotNone(session.state.deadline)
        self.app.processEvents()
        self.assertEqual(session.state.kind, "休息")
        self.assertIsNotNone(session.state.deadline)
        self.assertEqual(session.state.held, 0)

        # Unpaired focus settles to idle (generation unchanged) before queued middle-click fires.
        session.command(session.state.cancel)
        self.prefs.middle_click = "focus_toggle"
        self.assertTrue(session.state.start("专注", 25, paired=False, now=now[0]))
        gen = session.state.generation
        self.send(QEvent.MouseButtonPress, Qt.MiddleButton, Qt.MiddleButton)
        self.send(QEvent.MouseButtonRelease, Qt.MiddleButton)
        now[0] += 25 * 60 + 1
        session.advance()
        self.assertIsNone(session.state.kind)
        self.assertEqual(session.state.generation, gen)
        self.app.processEvents()
        self.assertIsNone(session.state.kind)

        # Unchanged stage still toggles normally.
        self.send(QEvent.MouseButtonPress, Qt.MiddleButton, Qt.MiddleButton)
        self.send(QEvent.MouseButtonRelease, Qt.MiddleButton)
        self.app.processEvents()
        self.assertEqual(session.state.kind, "专注")
        self.assertIsNotNone(session.state.deadline)

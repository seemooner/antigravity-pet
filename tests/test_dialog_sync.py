from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from chat_dialog import ChatDialog
from desktop_controls import DesktopControls
from star_card_style import PALETTES, TOKENS, card_style
from token_panel import TokenDialog


class DialogSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.pet = QWidget()
        self.pet.preferences = SimpleNamespace(options=SimpleNamespace(theme="dark"))
        self.addCleanup(self.pet.close)
        self.chat = ChatDialog(self.pet)
        self.addCleanup(self.chat.close)

    def populate(self):
        d = self.chat
        d.showNormal()
        self.app.processEvents()
        d.key.setText("temporary")
        d.input.setText("draft")
        d.history = [dict(role="assistant", content="message")]
        d.render_transcript()
        d.reply = Mock()
        d.busy(True)
        d.timeout.start(45000)
        return d.reply

    def test_minimize_and_private_exit_paths(self):
        d = self.chat
        for action in ("hide", "close", "escape", "reject", "done", "min-close", "min-hide"):
            with self.subTest(action=action):
                reply = self.populate()
                if action.startswith("min-"):
                    d.showMinimized()
                    self.app.processEvents()
                    self.assertTrue(d.isMinimized())
                    self.assertEqual(d.key.text(), "temporary")
                    self.assertTrue(d.history)
                    self.assertIs(d.reply, reply)
                    action = action[4:]
                if action == "escape":
                    QTest.keyClick(d, Qt.Key_Escape)
                elif action == "done":
                    d.done(1)
                else:
                    getattr(d, action)()
                reply.abort.assert_called_once()
                self.assertIsNone(d.reply)
                self.assertFalse(d.timeout.isActive())
                state = d.status.text()
                d.finish(reply, "late")
                d.check_size(reply)
                self.assertEqual(d.status.text(), state)
                self.assertFalse(d.key.text() or d.input.text() or d.history or d.transcript.toPlainText())

    @patch("wardrobe.wear", return_value=True)
    def test_live_sync_deduplicates_without_activation(self, wear):
        d = self.chat
        self.populate()
        d._set_status("warning", warn=True)
        before = d.transcript.toHtml()
        primary, fallback = TokenDialog(self.pet), TokenDialog(self.pet)
        for panel in (primary, fallback):
            panel.scan = Mock()
            panel.open_current = Mock()
            panel.show()
        d.open_current = Mock()
        ctl = Mock()
        ctl.chat, ctl.tokens = d, fallback
        ctl.menu = ctl.companion = None
        pet = ctl.pet
        pet.windowFlags.return_value = Qt.Window
        pet.dock = pet._quota_ui = pet.quota_client = None
        surface = Mock()
        surface.windowFlags.return_value = Qt.Window
        pet.stars.windows = {1: surface}
        pet.stars.token = primary
        options = ctl.preferences.options
        options.always_on_top = False
        options.theme = "light"
        self.app.processEvents()
        focus = self.app.focusWidget()
        DesktopControls.apply_options(ctl)
        self.assertIs(self.app.focusWidget(), focus)
        self.assertNotEqual(before, d.transcript.toHtml())
        self.assertIn(PALETTES["light"][3].lower(), d.transcript.toHtml().lower())
        self.assertEqual(d.status.text(), "warning")
        self.assertIn(TOKENS["light"]["warn_fg"], d.status.styleSheet())
        for widget in (d, primary, fallback):
            self.assertEqual(widget.styleSheet(), card_style("light"))
            widget.open_current.assert_not_called()
        ctl.tokens = primary
        options.theme = "dark"
        d._set_status("normal")
        with patch.object(primary, "_apply_theme", wraps=primary._apply_theme) as update:
            DesktopControls.apply_options(ctl)
            update.assert_called_once_with("dark")
        self.assertIn(PALETTES["dark"][4], d.status.styleSheet())
        DesktopControls.apply_options(ctl)
        surface.setWindowFlag.assert_not_called()
        self.assertEqual(pet.stars.place.call_count, 3)
        primary.scan.assert_not_called()
        fallback.scan.assert_not_called()

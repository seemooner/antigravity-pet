import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget, QStyle, QStyleOptionComboBox

from chat_dialog import ChatDialog
from chat_presets import ChatPreset, decode_presets, encode_presets, service_id, upsert
from pet_preferences import Preferences

URL = "https://example.invalid/V1"
FIRST = ChatPreset("猫" * 32, URL, "model")


class PresetTests(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(service_id(URL), service_id("HTTPS://EXAMPLE.INVALID:443/V1/chat/completions/"))
        self.assertNotEqual(service_id(URL), service_id(URL.lower()))
        self.assertNotEqual(service_id(URL), service_id("https://example.invalid:444/V1"))
        for args in (("a\n", URL, "m"), ("x" * 33, URL, "m"), ("a", URL, "m" * 121),
                     ("a", URL, "a\tb"), ("a", URL + "?token", "m"), ("a", URL + "%", "m")):
            with self.assertRaises(ValueError):
                ChatPreset(*args)
        items, index = upsert((ChatPreset(" Abc ", URL, "m"),), ChatPreset("abc", URL, " n "))
        self.assertEqual((len(items), index, items[0].model), (1, 0, "n"))
        raw = json.loads(encode_presets(items))
        raw[0]["key"] = "x"
        self.assertFalse(decode_presets(json.dumps(raw)))
        self.assertFalse(decode_presets(" " * 8192 + "[]"))

    def test_limits(self):
        items = tuple(ChatPreset(str(i), URL, "m") for i in range(12))
        self.assertEqual(decode_presets(encode_presets(items)), items)
        with self.assertRaises(ValueError):
            upsert(items, FIRST)
        extra = 8192 - len(encode_presets([FIRST]).encode())
        exact = ChatPreset(FIRST.name, URL + "x" * extra, FIRST.model)
        self.assertEqual(decode_presets(encode_presets([exact])), (exact,))
        with self.assertRaises(ValueError):
            encode_presets([ChatPreset(exact.name, exact.url + "x", exact.model)])

    def test_sync_failure_and_retry(self):
        for exists in (True, False):
            with TemporaryDirectory() as tmp:
                p = Preferences(Path(tmp) / "settings.ini")
                if exists:
                    self.assertTrue(p.save_chat_presets([FIRST]))
                old = p.chat_presets
                updated = (ChatPreset("other", URL, "m"),)
                with patch.object(QSettings, "status", return_value=QSettings.AccessError):
                    self.assertFalse(p.save_chat_presets(updated))
                self.assertEqual(p.chat_presets, old)
                self.assertEqual(p.store.contains("chat/presets"), exists)
                self.assertEqual(Preferences(p.path).chat_presets, old)
                self.assertTrue(p.save_chat_presets(updated))
                self.assertEqual(Preferences(p.path).chat_presets, updated)


class PresetDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pet = QWidget()
        self.addCleanup(self.pet.close)
        self.p = self.pet.preferences = Preferences(Path(tmp.name) / "prefs.ini")
        self.assertTrue(self.p.save_chat_presets([
            FIRST, ChatPreset("same", "https://EXAMPLE.invalid:443/V1/chat/completions/", "model"),
            ChatPreset("model", URL, "next"), ChatPreset("service", URL.lower(), "next")]))
        self.d = ChatDialog(self.pet)
        self.addCleanup(self.d.close)
        self.d.show()
        self.d.preset_box.setCurrentIndex(0)
        self.d.key.setText("secret")
        self.app.processEvents()

    def test_switch(self):
        d = self.d
        d.history = [{"role": "user", "content": "previous"}]
        with patch.object(d, "clear_chat", wraps=d.clear_chat) as clear:
            d.preset_box.setCurrentIndex(1)
            self.assertTrue(d.history)
            clear.assert_not_called()
            d.preset_box.setCurrentIndex(2)
            self.assertEqual(d.key.text(), "secret")
            self.assertFalse(d.history)
            clear.assert_called_once()
            d.preset_box.setCurrentIndex(3)
            self.assertFalse(d.key.text())
            self.assertEqual(clear.call_count, 2)
        d.url.setText("invalid")
        d.key.setText("temporary")
        d.preset_box.setCurrentIndex(0)
        self.assertFalse(d.key.text())
        d.model.setText("manual")
        self.assertEqual(d.preset_box.currentIndex(), -1)

    def test_save_and_failure(self):
        d = self.d
        old = self.p.chat_presets
        with patch.object(self.p, "_save_key", return_value=False):
            d.delete_preset.click()
            d.save_preset.click()
            d._name_dialog.setTextValue("new")
            d._name_dialog.accept()
            self.assertEqual(d.preset_box.currentIndex(), 0)
            self.assertEqual(self.p.chat_presets, old)
            self.assertIn("失败", d.status.text())
        d.save_preset.click()
        d._name_dialog.setTextValue("new")
        d._name_dialog.accept()
        self.assertEqual(d.preset_box.currentText(), "new")
        self.assertNotIn("secret", self.p.store.value("chat/presets"))
        d.delete_preset.click()
        self.assertEqual(self.p.chat_presets, old)

    def test_key_and_stale_dialog(self):
        d = self.d
        old = self.p.chat_presets
        for url, model, name in ((URL, "m", "secret1"), (URL + "/secret", "m", "n"),
                                 (URL, "secret", "n")):
            d.url.setText(url)
            d.model.setText(model)
            d.key.setText("secret")
            d.save_preset.click()
            d._name_dialog.setTextValue(name)
            d._name_dialog.accept()
            self.assertIn("密钥", d.status.text())
        d.model.setText("m")
        d.save_preset.click()
        dialog = d._name_dialog
        d._name_preset()
        self.assertIs(dialog, d._name_dialog)
        self.app.processEvents()
        focus = self.app.focusWidget()
        d.apply_theme("light")
        self.app.processEvents()
        self.assertIs(focus, self.app.focusWidget())
        dialog.setTextValue("late")
        d.hide()
        self.assertIsNone(d._name_dialog)
        dialog.accept()
        self.assertEqual(self.p.chat_presets, old)

    def test_expanded_geometry(self):
        d = self.d
        box = d.preset_box
        for theme in ("light", "dark"):
            d.apply_theme(theme)
            self.app.processEvents()
            self.assertTrue(d.conn_panel.isVisible())
            opt = QStyleOptionComboBox()
            box.initStyleOption(opt)
            rect = box.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, box)
            self.assertGreaterEqual(rect.width(), box.fontMetrics().horizontalAdvance(FIRST.name))
            self.assertGreaterEqual(rect.height(), box.fontMetrics().height())
            for widget in (box, d.save_preset, d.delete_preset, d.url, d.model, d.key):
                self.assertTrue(d.conn_panel.rect().contains(widget.geometry()))
            self.assertTrue(d.rect().contains(d.conn_panel.geometry()))
            self.assertFalse(box.geometry().intersects(d.save_preset.geometry()))

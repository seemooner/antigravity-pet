import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFrame

import diagnostics_report as report
from test_placement import PetFixture


class DiagnosticTests(PetFixture):
    def test_redaction(self):
        c = self.pet.controls
        sentinel = "SECRET_URL_HOST_KEY"
        url = "https://secret.example.com/v1"
        err_text = "SENSITIVE_EXCEPTION_DETAIL"
        self.prefs.middle_click = sentinel
        self.prefs.chat_presets = (SimpleNamespace(name="MySecretPreset", url=url, model="secret-model"),)
        fake_quota = SimpleNamespace(
            state=SimpleNamespace(groups=(SimpleNamespace(name="SECRET_GROUP"),)),
            refresh=Mock(side_effect=AssertionError),
        )
        fake_token = SimpleNamespace(
            data={"daily": {"2026-12-31": {"input": 10}}},
            refresh=Mock(side_effect=AssertionError),
            scan=Mock(side_effect=AssertionError),
        )
        with patch.object(c, "hotkeys", SimpleNamespace(active={}, conflicts={"find_pet": err_text},
                          errors={"find_pet": ("bind", 1409), sentinel: ("bind", 5)})), patch.object(
                report.diagnostics, "VERSION", sentinel), patch.object(
                self.pet, "quota_client", fake_quota), patch.object(
                c, "tokens", fake_token), patch.object(
                report, "read_limited", side_effect=OSError(err_text)), patch.object(
                QApplication, "clipboard", side_effect=AssertionError):
            data = report.collect(c)
            text = report.format_report(data)
            for forbidden in (sentinel, url, err_text, "MySecretPreset", "secret-model", "SECRET_GROUP",
                              str(Path.home()), os.environ.get("USERNAME", ""),
                              os.environ.get("LOCALAPPDATA", ""), os.environ.get("USERPROFILE", "")):
                if forbidden and len(forbidden) >= 3:
                    self.assertNotIn(forbidden, repr(data))
                    self.assertNotIn(forbidden, text)
            self.assertEqual(data["chat_presets"], 1)
            self.assertEqual(data["quota"], "cached")
            self.assertEqual(data["groups"], 1)
            self.assertEqual(data["token"], "cached")
            self.assertEqual(data["token_days"], 1)
            self.assertEqual(data["errors"], ["find_pet:1409"])
            self.assertIsNone(c._settings)
            fake_quota.refresh.assert_not_called()
            fake_token.refresh.assert_not_called()
            fake_token.scan.assert_not_called()

        fake_screens = [
            SimpleNamespace(size=lambda: SimpleNamespace(width=lambda: 1680, height=lambda: 1120),
                            devicePixelRatio=lambda: 1.5),
            SimpleNamespace(size=lambda: SimpleNamespace(width=lambda: 2048, height=lambda: 1152),
                            devicePixelRatio=lambda: 1.25),
        ]
        with patch.object(QApplication, "screens", return_value=fake_screens):
            dual = report.collect(c)
            self.assertEqual(dual["screens"], {"屏幕 1": [1680, 1120, 1.5], "屏幕 2": [2048, 1152, 1.25]})

    def test_manifest(self):
        path = self.prefs.path.with_name("manifest.json")
        with patch.object(report.diagnostics, "FROZEN", True), patch.object(report.diagnostics, "MANIFEST", path):
            self.assertEqual(report.manifest(), ("missing", 0))
            path.write_bytes(b" " * 262145)
            self.assertEqual(report.manifest(), ("invalid", 0))
            path.write_text(json.dumps(dict(version="2.4.0", asset_layout="wardrobe-v1", assets={"secret": "f"*64})))
            self.assertEqual(report.manifest(), ("ok", 1))

    def test_pages(self):
        d = self.pet.controls.settings
        d.open_current()
        d.resize(480, 450)
        save = d.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
        for i, first, last in ((0, d.pet_size, d.fullscreen_yield), (1, d.refresh, d.edits["open_chat"]),
                               (2, d.import_button, d.diagnostics_button)):
            d.tabs.setCurrentIndex(i)
            self.app.processEvents()
            first.setFocus()
            seen = set()
            for _ in range(45):
                widget = self.app.focusWidget()
                seen.add(widget)
                if widget is last or widget in (d.update_check_button, d.onboarding_button):
                    area = d.tabs.currentWidget().viewport()
                    self.assertTrue(area.rect().contains(widget.mapTo(area, widget.rect().center())))
                if widget is save:
                    break
                QTest.keyClick(widget, Qt.Key_Tab)
                self.app.processEvents()
            self.assertIn(last, seen)
            self.assertIn(save, seen)
        cards = d.tabs.widget(2).findChildren(QFrame, "infoCard")
        self.assertEqual(len(cards), 5)
        self.assertTrue(cards[-1].isAncestorOf(d.diagnostics_button))
        self.assertIn(d.update_check_button, seen)
        self.assertIn(d.onboarding_button, seen)
        self.assertIn(d.restore_backup_button, seen)
        self.assertIn(d.export_backup_button, seen)
        with patch.object(QApplication, "clipboard", side_effect=AssertionError):
            panel = report.DiagnosticsDialog(d)
            panel.show()
            self.app.processEvents()
            self.assertTrue(panel.text.isReadOnly())
            self.assertTrue(panel.rect().contains(panel.copy_button.mapTo(panel, panel.copy_button.rect().bottomRight())))
            panel.close()

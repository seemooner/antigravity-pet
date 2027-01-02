from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import onboarding as guide
from pet_preferences import Preferences
from test_placement import PetFixture


class FreshTests(TestCase):
    def test_exact_paths(self):
        for name in ("custom.ini", *guide.PROFILE_FILES):
            with TemporaryDirectory() as tmp:
                prefs = Preferences(Path(tmp) / "custom.ini")
                self.assertTrue(guide.sample_fresh_profile(prefs))
                file = Path(tmp) / name
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(b"bad")
                self.assertFalse(guide.sample_fresh_profile(prefs))

    def test_errors_and_seen(self):
        with TemporaryDirectory() as tmp:
            prefs = Preferences(Path(tmp) / "test.ini")
            with patch("os.path.lexists", side_effect=PermissionError):
                self.assertFalse(guide.sample_fresh_profile(prefs))
            with patch.object(prefs, "_save_key", side_effect=OSError):
                self.assertFalse(prefs.mark_onboarding_seen())
            self.assertTrue(prefs.mark_onboarding_seen())
            self.assertTrue(Preferences(prefs.path).onboarding_seen)

    def test_hints(self):
        with TemporaryDirectory() as tmp, patch("diagnostics_report._manifest", return_value=("ok", 3, "core-v1")):
            prefs = Preferences(Path(tmp) / "test.ini")
            with patch("costume_paths.active", return_value={}):
                self.assertIn("WardrobePack", guide.wardrobe_hint(prefs))
            with patch("costume_paths.active", return_value={"volt": "x"}):
                self.assertIn("已索引", guide.wardrobe_hint(prefs))


class GuideTests(PetFixture):
    def setUp(self):
        super().setUp()
        self.c = self.pet.controls
        self.c._fullscreen_probe = lambda hwnd: False
        self.pet.show()

    def test_once_on_show_even_if_save_fails(self):
        with patch.object(self.prefs, "mark_onboarding_seen", return_value=False) as save:
            guide.try_show(self.c)
            self.app.processEvents()
            dialog = self.pet.findChild(guide.OnboardingDialog)
            self.assertTrue(dialog.isVisible())
            QTest.keyClick(dialog, Qt.Key_Escape)
            guide.try_show(self.c)
            save.assert_called_once()

    def test_retries(self):
        self.c._fullscreen_probe = lambda hwnd: True
        with patch("onboarding.QTimer") as timer:
            guide.try_show(self.c)
            for i in range(5):
                delay, parent, call = timer.singleShot.call_args.args
                self.assertEqual(delay, 3000)
                call()
            self.assertEqual(timer.singleShot.call_count, 5)
        self.assertFalse(self.c._onboarding_shown)
        self.assertFalse(self.prefs.onboarding_seen)

    def test_permanent_or_temporary(self):
        with patch("onboarding.QTimer") as timer:
            self.pet.hide()
            guide.try_show(self.c)
            self.pet.show()
            with patch.object(QApplication, "activeModalWidget", return_value=self.pet):
                guide.try_show(self.c)
            self.c._wardrobe_open = True
            guide.try_show(self.c)
            self.prefs.options = replace(self.prefs.options, start_hidden=True)
            guide.try_show(self.c)
            self.assertEqual(timer.singleShot.call_count, 3)
        self.assertFalse(self.c._onboarding_shown)

    def test_replay_blocked_hidden_and_fullscreen_preserves_edits(self):
        d = self.c.settings
        self.pet.hide()
        d.open_current()
        before = d.top.isChecked()
        d.top.setChecked(not before)
        guide.show_guide(self.c, d)
        dialog = d.findChild(guide.OnboardingDialog)
        with patch("wardrobe.Wardrobe") as wardrobe:
            dialog.wardrobe_button.click()
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertTrue(d.isVisible())
            self.assertEqual(d.top.isChecked(), not before)
            self.assertTrue(dialog.notice.isVisible())
            self.assertIn("显示", dialog.notice.text())
            wardrobe.assert_not_called()
            self.assertFalse(self.c._wardrobe_open)
            self.pet.show()
            self.c._fullscreen_probe = lambda hwnd: True
            dialog.wardrobe_button.click()
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertTrue(d.isVisible())
            self.assertEqual(d.top.isChecked(), not before)
            self.assertIn("全屏", dialog.notice.text())
            wardrobe.assert_not_called()
            self.assertFalse(self.c._wardrobe_open)
        dialog.reject()
        d.reject()

    def test_replay_warns_discard_then_opens_once(self):
        d = self.c.settings
        d.open_current()
        before = d.top.isChecked()
        d.top.setChecked(not before)
        guide.show_guide(self.c, d)
        dialog = d.findChild(guide.OnboardingDialog)
        with patch("wardrobe.Wardrobe") as wardrobe:
            dialog.wardrobe_button.click()
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertTrue(d.isVisible())
            self.assertEqual(d.top.isChecked(), not before)
            self.assertIn("未保存改动", dialog.notice.text())
            wardrobe.assert_not_called()
            dialog.wardrobe_button.click()
            self.assertFalse(dialog.isVisible())
            self.assertFalse(d.isVisible())
            wardrobe.assert_not_called()
            self.app.processEvents()
            wardrobe.assert_called_once_with(self.pet)
            self.assertFalse(self.c._wardrobe_open)

    def test_queued_wardrobe_rechecks_settings_and_fullscreen(self):
        d = self.c.settings
        for blocker in ("settings", "fullscreen"):
            with patch("wardrobe.Wardrobe") as wardrobe:
                self.c._fullscreen_probe = lambda hwnd: False
                self.c.open_wardrobe(require_visible=True)
                self.assertTrue(self.c._wardrobe_open)
                if blocker == "settings":
                    d.open_current()
                else:
                    self.c._fullscreen_probe = lambda hwnd: True
                self.app.processEvents()
                wardrobe.assert_not_called()
                self.assertFalse(self.c._wardrobe_open)
                if d.isVisible():
                    d.reject()

    def test_first_run_jump_opens_once(self):
        guide.show_guide(self.c)
        dialog = self.pet.findChild(guide.OnboardingDialog)
        with patch("wardrobe.Wardrobe") as wardrobe:
            dialog.wardrobe_button.click()
            self.assertFalse(dialog.isVisible())
            self.app.processEvents()
            wardrobe.assert_called_once_with(self.pet)
            self.assertFalse(self.c._wardrobe_open)

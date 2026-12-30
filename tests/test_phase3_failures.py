from dataclasses import replace
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QWidget

import wardrobe
from book_dialog import BookDialog
from dock_quota import DockQuota, DEMO_GROUPS
from instance_guard import LaunchResult
from memory_book import FLAGS, MemoryBook, empty
from pet_preferences import COSTUMES, Preferences
from pet_v01 import start_interactive_instance
from test_phase2_rendering import make_pack


class FailureUiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pet = QWidget()
        self.addCleanup(self.pet.close)
        self.pet.preferences = Preferences(self.root / "settings.ini")

    def test_wardrobe_disables_only_bad_atlas_pack_or_thumbnail(self):
        self.pet.costume = "original"
        self.pet.base_pack = make_pack(self.root / "pack", classic=True)
        atlas_root = self.root / "v19-poses"
        atlas_root.mkdir()
        atlas = QImage(1252, 1252, QImage.Format_RGBA8888)
        atlas.fill(QColor("blue"))
        for key in ("rainbow", "carbon", "volt"):
            self.assertTrue(atlas.save(str(atlas_root / f"{wardrobe.STYLES[key]}.png")))
        (atlas_root / f"{wardrobe.STYLES['soda']}.png").write_bytes(b"corrupt")

        def pack(path, base):
            if path.name == "volt":
                raise ValueError("damaged pack index")
            return base

        def thumbnail(pet, key):
            return QImage() if key == "carbon" else atlas

        def wear(pet, key, match_colors):
            pet.costume = key
            return True

        with patch.object(wardrobe, "ROOT", self.root), patch.object(wardrobe, "costume_pack", side_effect=pack), \
             patch.object(wardrobe, "thumbnail", side_effect=thumbnail), patch.object(wardrobe, "wear", side_effect=wear), \
             patch("tools.rig_v19_r5.layers"):
            dialog = wardrobe.Wardrobe(self.pet)
            self.addCleanup(dialog.hide)
            dialog.show()
            self.app.processEvents()
            buttons = {key: dialog.group.button(i) for i, key in enumerate(COSTUMES)}
            for key in ("carbon", "volt", "soda"):
                self.assertFalse(buttons[key].isEnabled())
                self.assertTrue(buttons[key].accessibleName())
            self.assertTrue(buttons["original"].isChecked())
            self.assertTrue(buttons["original"].hasFocus())
            buttons["rainbow"].click()
            self.assertTrue(buttons["rainbow"].isChecked())
            self.assertTrue(buttons["rainbow"].hasFocus())
            self.assertEqual(self.pet.costume, "rainbow")
            self.assertTrue(dialog.apply.isEnabled())
            self.assertTrue(dialog.notice.text())

    def test_packaged_costume_hash_detects_corruption_beyond_sampled_frames(self):
        folder = self.root / "v19-polish" / "rainbow"
        folder.mkdir(parents=True)
        atlas = self.root / "preview.png"
        atlas.write_bytes(b"atlas")
        index = folder / "index.json"
        index.write_bytes(b"index")
        frames = folder / "frames.bin"
        frames.write_bytes(b"first block, last block")
        manifest = self.root / "build.json"
        manifest.write_text(json.dumps({"assets": {
            path.relative_to(self.root).as_posix(): wardrobe.digest(path) for path in (atlas, index, frames)
        }}), "utf8")
        with patch.object(wardrobe, "ROOT", self.root), patch.object(wardrobe, "FROZEN", True), \
             patch.object(wardrobe, "MANIFEST", manifest):
            wardrobe.verify_costume_files(atlas, folder)
            frames.write_bytes(b"first block, last block (damaged)")
            with self.assertRaisesRegex(ValueError, "resource hash mismatch"):
                wardrobe.verify_costume_files(atlas, folder)

    def test_packaged_costume_hash_rejects_null_or_missing_wardrobe_entries(self):
        folder = self.root / "v19-polish" / "rainbow"
        folder.mkdir(parents=True)
        atlas = self.root / "preview.png"
        atlas.write_bytes(b"atlas")
        index = folder / "index.json"
        index.write_bytes(b"index")
        frames = folder / "frames.bin"
        frames.write_bytes(b"frames")
        manifest = self.root / "build.json"
        full_assets = {path.relative_to(self.root).as_posix(): wardrobe.digest(path) for path in (atlas, index, frames)}
        with patch.object(wardrobe, "ROOT", self.root), patch.object(wardrobe, "FROZEN", True), \
             patch.object(wardrobe, "MANIFEST", manifest):
            for payload, pattern in (
                ([], "Invalid build manifest"),
                ({"assets": None}, "Invalid build manifest assets"),
                ({"assets": []}, "Invalid build manifest assets"),
                ({"asset_layout": "wardrobe-v1"}, "Invalid build manifest assets"),
                ({"asset_layout": "wardrobe-v1", "assets": {k: v for k, v in full_assets.items() if not k.endswith("frames.bin")}},
                 "Missing costume resource hash"),
                ({"asset_layout": "wardrobe-v1", "assets": {**full_assets, atlas.relative_to(self.root).as_posix(): 123}},
                 "Invalid costume resource hash"),
            ):
                with self.subTest(payload=payload):
                    manifest.write_text(json.dumps(payload), "utf8")
                    with self.assertRaisesRegex(ValueError, pattern):
                        wardrobe.verify_costume_files(atlas, folder)
            manifest.write_text(json.dumps({"asset_layout": "wardrobe-v1", "assets": full_assets}), "utf8")
            wardrobe.verify_costume_files(atlas, folder)

    def test_wardrobe_cancel_falls_back_to_original_when_saved_costume_fails(self):
        prefs = self.pet.preferences
        self.assertTrue(prefs.save(replace(prefs.options, costume="rainbow", match_colors=True)))
        self.pet.costume = "rainbow"
        self.pet.base_pack = make_pack(self.root / "pack", classic=True)
        atlas = QImage(128, 128, QImage.Format_RGBA8888)
        atlas.fill(QColor("blue"))
        restore_broken = False

        def fake_wear(pet, key, match_colors):
            if restore_broken and key == "rainbow":
                return False
            pet.costume = key
            return True

        with patch.object(wardrobe, "checked_pack", return_value=self.pet.base_pack), \
             patch.object(wardrobe, "thumbnail", return_value=atlas), \
             patch.object(wardrobe, "wear", side_effect=fake_wear), \
             patch.object(wardrobe.QMessageBox, "warning") as warning:
            dialog = wardrobe.Wardrobe(self.pet)
            self.addCleanup(dialog.hide)
            dialog.group.button(COSTUMES.index("carbon")).click()
            self.assertEqual(self.pet.costume, "carbon")
            restore_broken = True
            dialog.reject()
            self.assertEqual(self.pet.costume, "original")
            self.assertEqual(prefs.options.costume, "rainbow")
            self.assertTrue(prefs.options.match_colors)
            self.assertIn("切回原版", dialog.notice.text())
            warning.assert_called_once()

    def test_group_failure_rolls_back_combo_and_survives_reopen(self):
        prefs = self.pet.preferences
        one, two = list(DEMO_GROUPS)[:2]
        self.assertTrue(prefs.save(replace(prefs.options, theme="light", quota_group=one)))
        prefs.store.setValue("custom/value", "keep")
        prefs.store.sync()
        panel = DockQuota(self.pet)
        store = QSettings(str(prefs.path), QSettings.IniFormat)
        writer = Mock(wraps=store)
        writer.status.side_effect = [QSettings.NoError, QSettings.AccessError]
        calls = 0

        def sync():
            nonlocal calls
            calls += 1
            if calls != 2:
                store.sync()

        writer.sync.side_effect = sync
        with patch("pet_preferences.QSettings", return_value=writer) as factory:
            factory.IniFormat = QSettings.IniFormat
            factory.NoError = QSettings.NoError
            panel.groups.setCurrentText(two)
        self.assertEqual(writer.setValue.call_args_list[0].args, ("quota/group", two))
        self.assertEqual(writer.setValue.call_args_list[1].args, ("quota/group", one))
        self.assertEqual((panel.group, panel.preferred_group, panel.groups.currentText()), (one, one, one))
        self.assertEqual(prefs.options.quota_group, one)
        self.assertIn("无法保存额度组", panel.status.text())
        reopened = Preferences(prefs.path)
        self.assertEqual((reopened.options.quota_group, reopened.options.theme), (one, "light"))
        self.assertEqual(reopened.store.value("custom/value"), "keep")
        code = ("import json, sys; from pet_preferences import Preferences; "
                "p = Preferences(sys.argv[1]); "
                "print(json.dumps([p.options.quota_group, p.options.theme, p.store.value('custom/value')]))")
        result = subprocess.check_output([sys.executable, "-B", "-c", code, str(prefs.path)], text=True, timeout=8)
        self.assertEqual(json.loads(result), [one, "light", "keep"])
        panel.groups.setCurrentText(two)
        self.assertEqual(Preferences(prefs.path).options.quota_group, two)
        self.assertNotIn("无法保存额度组", panel.status.text())

    def test_damaged_book_normal_save_and_cancel_keep_exact_bytes(self):
        path = self.root / "companion.json"
        damaged = path.with_suffix(".memory.json")
        original = b"\xff{\r\n"
        damaged.write_bytes(original)
        book = self.pet.book = MemoryBook(path)
        self.pet.controls = SimpleNamespace(care=Mock())
        self.pet.dismiss_reaction = Mock()
        self.assertTrue(book.read_failed)
        self.assertFalse(book.configure(dict.fromkeys(FLAGS, False), "", ""))
        self.assertFalse(book.save(empty()))
        dialog = BookDialog(self.pet)
        self.addCleanup(dialog.close)
        save = next(button for button in dialog.findChildren(QPushButton) if button.text() == "保存")
        self.assertFalse(save.isEnabled())
        dialog.commit()
        with patch("book_dialog.QMessageBox.question", return_value=QMessageBox.No) as question:
            dialog.clear_book()
            self.assertEqual(question.call_args.args[-1], QMessageBox.No)
        self.assertEqual(damaged.read_bytes(), original)
        self.assertTrue(MemoryBook(path).read_failed)
        with patch("book_dialog.QMessageBox.question", return_value=QMessageBox.Yes):
            dialog.clear_book()
        self.assertFalse(book.read_failed)
        self.assertEqual(MemoryBook(path).data, empty())
        self.assertNotEqual(damaged.read_bytes(), original)

    def test_launch_result_stops_unreachable_secondary_with_warning(self):
        profile = self.root / "separate.ini"
        with patch("instance_guard.Instance") as factory, patch("pet_v01.QMessageBox.warning") as warning:
            factory.return_value.start.return_value = LaunchResult.PRIMARY
            self.assertEqual(start_interactive_instance(profile), (factory.return_value, None))
            factory.return_value.start.return_value = LaunchResult.ACTIVATED
            self.assertEqual(start_interactive_instance(profile), (None, 0))
            warning.assert_not_called()
            factory.return_value.start.return_value = LaunchResult.UNREACHABLE
            self.assertEqual(start_interactive_instance(profile), (None, 1))
            self.assertIn("无法唤醒", warning.call_args.args[-1])
            factory.return_value.start.side_effect = OSError("lock")
            self.assertEqual(start_interactive_instance(profile), (None, 1))
            self.assertIn("配置目录", warning.call_args.args[-1])

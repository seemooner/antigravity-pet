from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from companion_dialog import CompanionDialog
from companion_personal import Names, NamesDialog, Personalization, reaction
from companion_state import CompanionStore, STAGES, memorial_greeting, INTERACTION_KINDS, MILESTONES, milestone_progress
from motion import MotionPack
from pet_v01 import Pet
from test_companion_v14 import _make_pack


class ProfileTests(unittest.TestCase):
    def test_validation_and_local_only(self):
        self.assertEqual(Names("  星星  ").pet, "星星")
        for bad in ("a" * 13, "a\nb", "a\u202eb", 12):
            with self.assertRaises(ValueError):
                Names(bad)
        with self.assertRaises(ValueError):
            Names(bubbles="false")
        with TemporaryDirectory() as folder:
            source = Path(folder) / "companion-state-v1.json"
            profile = Personalization(source)
            self.assertFalse(profile.names.bubbles)
            names = Names("星星", "小雨", True)
            profile.save(names)
            self.assertFalse(source.exists())
            self.assertEqual(Personalization(source).names, names)
            profile.path.write_text("bad json")
            other = Personalization(source)
            self.assertTrue(other.invalid)
            self.assertEqual(other.names, Names())
            self.assertEqual(profile.path.read_text(), "bad json")

    def test_stage_replies_and_unlock_priority(self):
        for kind in INTERACTION_KINDS:
            replies = [reaction(Names(), kind, 1, level=s.level) for s in STAGES]
            self.assertEqual(len(set(replies)), 5)
            for s in STAGES:
                self.assertNotEqual(replies[s.level-1], reaction(Names(), kind, 2, level=s.level))
                self.assertIn("七日同行", reaction(Names(), kind, 1, ("七日同行",), level=s.level))

    def test_memorial_dates(self):
        store = CompanionStore()
        store.record_presence("2024-02-29")
        snap = store.snapshot
        self.assertIn("初次相遇", memorial_greeting(snap, date(2024, 2, 29)))
        self.assertFalse(memorial_greeting(snap, date(2024, 3, 6)))
        self.assertIn("1 周年", memorial_greeting(snap, date(2025, 2, 28)))
        self.assertFalse(memorial_greeting(snap, date(2028, 2, 28)))
        self.assertIn("4 周年", memorial_greeting(snap, date(2028, 2, 29)))
        for n in range(1, 30):
            store.record_presence(f"2024-04-{n:02d}")
        self.assertIn("七日同行", memorial_greeting(store.snapshot, date(2024, 4, 6)))
        self.assertIn("满月之约", memorial_greeting(store.snapshot, date(2024, 4, 29)))

    def test_reactions_and_priority(self):
        names = Names(owner="小雨")
        for kind in INTERACTION_KINDS:
            self.assertTrue(reaction(names, kind, 1).startswith("小雨，"))
            self.assertNotEqual(reaction(names, kind, 1), reaction(names, kind, 2))
        self.assertIn("七日同行", reaction(names, "tap", 2, ("七日同行",)))


class PersonalDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        _make_pack(root / "pack")
        self.pet = Pet(MotionPack(root / "pack"), companion_path=root / "my-state.json")
        # Destroy this test's Qt window tree on the GUI thread before another
        # test creates menus or starts a background decoder.
        self.addCleanup(self.app.sendPostedEvents, self.pet, QEvent.DeferredDelete)
        self.addCleanup(self.pet.deleteLater)
        self.addCleanup(self.pet.close)
        self.pet.show()
        self.d = CompanionDialog(self.pet)
        self.addCleanup(self.d.close)
        self.d.show()
        self.app.processEvents()

    def test_idle_animation_is_not_manual_interaction(self):
        p = self.pet
        p.personal.save(Names(bubbles=True))
        before = p.companion.path.read_bytes()
        p.track_started -= 60
        with patch.object(type(p.idle_policy), "sample", return_value="blink"):
            p.update_frame()
        self.assertIsNotNone(p.ambient_id)
        self.assertEqual(p.companion.path.read_bytes(), before)
        self.assertIsNone(p.last_reaction)
        self.assertIsNone(p.reaction_bubble)
        p.start_interaction("blink")
        self.assertEqual(p.companion.snapshot.interactions["manual"], 1)
        self.assertTrue(p.reaction_bubble.isVisible())

    def test_memorial_rollover_and_reset(self):
        p, d = self.pet, self.d
        p.companion.snapshot = replace(p.companion.snapshot, first_met_date="2025-01-01")
        d.calendar.today = lambda: date(2026, 1, 1)
        d.day_clock.timeout.emit()
        self.assertIn("1 周年", d.blessing.text())
        d.tabs.setCurrentIndex(1)
        self.assertIn("1 周年", d.calendar.cells[-1].toolTip())
        d.calendar.today = lambda: date(2026, 1, 2)
        d.day_clock.timeout.emit()
        self.assertTrue(d.blessing.isHidden())
        p.reset_companion()
        d.refresh()
        self.assertNotIn("周年", d.calendar.cells[-2].toolTip())
        d.hide()
        self.assertFalse(d.day_clock.isActive())

    def test_preview_save_cancel_reset(self):
        before = self.pet.companion.path.read_bytes()
        editor = NamesDialog(self.d, self.pet.personal, "初遇", "light")
        editor.pet_name.setText("<b>小紫</b>")
        editor.owner_name.setText("阿星")
        self.assertEqual(editor.sample.textFormat(), Qt.PlainText)
        self.assertIn("阿星", editor.sample.text())
        editor.reject()
        self.assertEqual(self.pet.personal.names, Names())
        editor.commit()
        self.d.refresh()
        self.assertEqual(self.d.stage_title.text(), "<b>小紫</b>")
        self.assertEqual(self.d.stage_title.textFormat(), Qt.PlainText)
        self.assertIn("阿星", self.d.stage_note.text())
        self.assertEqual(self.pet.companion.path.read_bytes(), before)
        self.pet.reset_companion()
        self.assertEqual(self.pet.personal.names.owner, "阿星")
        editor.defaults()
        editor.commit()
        self.assertEqual(self.pet.personal.names, Names())

    def test_failed_save_does_not_apply(self):
        editor = NamesDialog(self.d, self.pet.personal, "初遇", "dark")
        editor.pet_name.setText("小紫")
        with patch("companion_personal.QSaveFile.open", return_value=False):
            editor.commit()
        self.assertNotEqual(editor.result(), QDialog.Accepted)
        self.assertEqual(self.pet.personal.names, Names())
        self.assertIn("失败", editor.error.text())

    def test_unlock_and_calendar(self):
        p = self.pet
        self.assertEqual(set(milestone_progress(p.companion.snapshot)), {m.id for m in MILESTONES})
        for _ in range(4):
            p.record_companion("chat")
        self.d.refresh()
        self.assertEqual(self.d.milestone_tiles["chat_confidant"][3].text(), "4 / 5")
        p.record_companion("chat")
        self.d.refresh()
        self.assertIn("桌角闲谈", self.d.stage_note.text())
        self.d.tabs.setCurrentIndex(1)
        self.assertIn("桌角闲谈", self.d.calendar.cells[-1].toolTip())
        self.assertEqual(self.d.milestone_tiles["chat_confidant"][3].text(), date.today().isoformat())
        p.record_companion("chat")
        self.assertFalse(p.last_reaction[2])
        p.reset_companion()
        self.d.refresh()
        self.assertNotIn("桌角闲谈", self.d.calendar.cells[-1].toolTip())
        self.assertIsNone(p.last_reaction)

    def test_bubble_opt_in_cooldown_and_hide(self):
        p = self.pet
        p.record_companion("tap")
        self.assertIsNone(p.reaction_bubble)
        p.personal.save(Names("小紫", "阿星", True))
        p.record_companion("tap")
        b = p.reaction_bubble
        self.assertTrue(b.isVisible())
        self.assertTrue(b.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(b.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertIn("阿星", b.text())
        line = b.text()
        p.record_companion("tap")
        self.assertEqual(b.text(), line)
        b.present("新纪念", "light", important=True)
        self.assertEqual(b.text(), "新纪念")
        self.assertTrue(p.screen().availableGeometry().contains(b.frameGeometry()))
        b.timer.start(10)
        QTest.qWait(50)
        self.assertFalse(b.isVisible())
        b.present("再见", "dark", important=True)
        p.hide()
        self.assertFalse(b.isVisible())
        self.assertFalse(b.timer.isActive())
        p.record_companion("chat")
        self.assertFalse(b.isVisible())

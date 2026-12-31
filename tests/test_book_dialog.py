import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from book_dialog import BookDialog
from memory_book import MemoryBook, FLAGS
from star_card_style import card_style


class BookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        pet = self.pet = QWidget()
        self.addCleanup(pet.close)
        pet.preferences = SimpleNamespace(options=SimpleNamespace(theme="dark"))
        pet.controls = SimpleNamespace(care=Mock())
        pet.dismiss_reaction = Mock()
        pet.book = self.book = MemoryBook(None)
        self.flags = dict.fromkeys(FLAGS, True)
        self.book.configure(self.flags, "drink", "01-02")
        self.d = BookDialog(pet)
        self.addCleanup(self.d.close)
        self.d.open_current()
        self.app.processEvents()

    def test_front_theme_and_cancel(self):
        d = self.d
        d.day.setText("08-16")
        d.open_current()
        d.clear_book()
        child = d._confirm
        d.clear_book()
        self.assertIs(child, d._confirm)
        d.apply_theme("light")
        self.assertEqual(child.styleSheet(), card_style("light"))
        self.assertEqual(d.day.text(), "08-16")
        QTest.keyClick(child, Qt.Key_Escape)
        self.assertIsNone(d._confirm)
        self.assertEqual(self.book.revision, 1)
        d.clear_book()
        d.close()
        self.assertIsNone(d._confirm)
        d.open_current()
        self.assertEqual(d.day.text(), "01-02")
        d.clear_book()
        d._confirm.confirm_btn.click()
        self.assertEqual(self.book.revision, 2)
        self.assertFalse(d.isVisible())

    def test_stale_and_append(self):
        d = self.d
        d.day.setText("08-16")
        self.book.record("tap", "")
        d.commit()
        self.assertTrue(self.book.data["days"])
        self.assertEqual(self.book.data["day"], "08-16")
        d.open_current()
        d.checks["diary"].setChecked(False)
        d.commit()
        self.book.clear()
        d._confirm.confirm_btn.click()
        self.assertIn("记录已更新", d.notice.text())
        self.assertFalse(d.checks["remember"].isChecked())
        self.assertEqual(self.book.data["day"], "")
        self.book.configure(self.flags, "", "")
        d.commit()
        self.assertTrue(d.checks["remember"].isChecked())
        self.assertTrue(d.isVisible())

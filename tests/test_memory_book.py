from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from memory_book import MemoryBook, FLAGS, empty
from pet_behavior import Mood


class MemoryTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "state.json"
        self.book = MemoryBook(self.source)
        self.flags = dict.fromkeys(FLAGS, True)

    def test_default_and_privacy(self):
        self.book.record("chat", "happy")
        self.assertFalse(self.book.path.exists())
        self.book.configure(self.flags, "drink", "02-29")
        self.book.record("chat", "fond")
        self.book.record("SECRET_TEXT", "unknown")
        self.assertNotIn("SECRET_TEXT", self.book.path.read_text())
        self.assertEqual(MemoryBook(self.source).data["favorite"], "drink")
        self.book.configure(dict.fromkeys(FLAGS, False), "drink", "02-29")
        self.assertEqual(MemoryBook(self.source).data, empty())

    def test_day_rotation(self):
        self.book.configure(self.flags, "", "")
        for n in range(35):
            day = date(2026, 1, 1) + timedelta(days=n)
            self.book.record("tap", "happy", day)
        self.book.record("chat", "fond", day)
        rows = MemoryBook(self.source).data["days"]
        self.assertEqual(len(rows), 30)
        self.assertEqual(min(rows), "2026-01-06")
        self.assertEqual(rows[day.isoformat()], {"tap":1,"chat":1})

    def test_mood_expiry_and_clock_rollback(self):
        self.book.configure(self.flags, "", "")
        with patch("memory_book.time.time", return_value=10000):
            self.book.record("manual","happy")
        for age, expected in [(-1,"calm"), (900,"happy"), (1800,"calm")]:
            mood = Mood(lambda: 0)
            with patch("memory_book.time.time", return_value=10000+age):
                MemoryBook(self.source).restore(mood)
            self.assertEqual(mood.read(), expected)
            if age == 900:
                self.assertEqual(mood.until, 15000)

    def test_invite_and_date(self):
        self.book.configure(self.flags, "drink", "12-20")
        self.assertIsNone(self.book.invitation(datetime.now(), "fond"))
        self.book.last_contact -= 601
        self.assertEqual(self.book.invitation(datetime(2026,12,20), "fond")[1], "wave_both")
        self.assertEqual(self.book.invitation(datetime(2026,12,21), "happy")[1], "drink")
        with self.assertRaises(ValueError):
            self.book.configure(self.flags, "", "02-30")

    def test_corruption_protected(self):
        import json
        self.book.path.write_text(json.dumps(empty() | {"stamp": 10**400}))
        self.assertTrue(MemoryBook(self.source).error)
        self.book.path.write_text("{")
        book = MemoryBook(self.source)
        self.assertTrue(book.error)
        book.record("chat", "fond")
        self.assertEqual(book.path.read_text(), "{")

    def test_transient_failure_does_not_lock_settings(self):
        with patch("memory_book.QSaveFile") as writer:
            writer.return_value.open.return_value = False
            self.assertFalse(self.book.configure(self.flags, "drink", "08-06"))
        self.assertFalse(self.book.read_failed)
        self.assertTrue(self.book.configure(self.flags, "drink", "08-06"))
        self.assertFalse(self.book.error)
        self.book.record("tap", "happy")
        self.assertTrue(self.book.data["days"])

    def test_strict_anniversary(self):
        for day in ("8-6", "02-31", 123):
            with self.assertRaises(ValueError):
                self.book.configure(self.flags, "drink", day)

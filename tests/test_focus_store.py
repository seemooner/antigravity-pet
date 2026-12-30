import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from focus_store import FocusStore, empty


class HistoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "companion-state-v1.json"
        self.file = self.path.with_suffix(".focus.json")
        self.day = date(2026, 12, 30)

    def load(self):
        return FocusStore(self.path, lambda: self.day)

    def test_retention_and_dynamic_day(self):
        store = self.load()
        for age in (90, 89, 0):
            store.record(self.day - timedelta(days=age), 15)
        store = self.load()
        self.assertEqual(len(store.data["daily"]), 2)
        self.assertIn("1 轮 · 15", store.summary()[0])
        self.day += timedelta(days=1)
        self.assertIn("0 轮", store.summary()[0])
        store = self.load()
        self.assertEqual(len(store.data["daily"]), 1)
        self.assertEqual(store.data["total_minutes"], 45)
        self.assertEqual(store.data["total_sessions"], 3)
        self.assertFalse(self.path.exists())

    def test_invalid_never_overwritten(self):
        row = dict(sessions=1, minutes=15)
        for value in (None, [], dict(empty(), version=True), dict(empty(), version=2),
                      dict(empty(), total_minutes=-1), dict(empty(), total_sessions=0.0),
                      dict(empty(), daily={"20261230": row}, total_sessions=1, total_minutes=15),
                      dict(empty(), daily={"2026-12-30": row}, total_minutes=15),
                      dict(empty(), daily={"2026-12-30": row}, total_sessions=1),
                      dict(empty(), daily={"2026-12-30": dict(row, minutes=False)}, total_sessions=1)):
            raw = json.dumps(value).encode() if value is not None else b"{"
            self.file.write_bytes(raw)
            store = self.load()
            self.assertTrue(store.read_failed)
            store.record(self.day, 15)
            self.assertEqual(self.file.read_bytes(), raw)
        self.assertTrue(store.reset())
        self.assertEqual(self.load().data, empty())

    def test_failed_save_is_atomic(self):
        store = self.load()
        store.record(self.day, 5)
        before = self.file.read_bytes()
        with patch("focus_store.os.replace", side_effect=PermissionError):
            store.record(self.day, 25)
            self.assertIn("未保存", store.summary()[0])
            self.assertFalse(store.reset())
            self.assertEqual(self.file.read_bytes(), before)
            self.assertEqual(list(self.path.parent.iterdir()), [self.file])
        store.record(self.day, 7)
        self.assertEqual(self.load().data["total_minutes"], 37)

    def test_unreadable_and_memory(self):
        with patch.object(Path, "read_text", side_effect=PermissionError) as read:
            self.assertTrue(self.load().read_failed)
            with patch("focus_store.NamedTemporaryFile") as write:
                store = FocusStore()
                store.record(date.today(), 5)
                store.reset()
                write.assert_not_called()
            read.assert_called_once()

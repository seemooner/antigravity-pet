import codecs
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget

from token_panel import TokenDialog, format_token_export, snapshot_token_export, write_export_file


def data():
    return dict(scanned_at="2026-12-30T10:00:00", read=1, files=1, failed=0, unique=2,
                undated={}, span_label="private", daily={
                    "2026-12-28": dict(count=1, input=0, output=3, path="private"),
                    "2026-12-30": dict(count=1, input=5)})


class ExportTests(unittest.TestCase):
    def test_aggregate(self):
        source = data()
        snap = snapshot_token_export(source, 0, date.today())
        source["daily"].clear()
        self.assertIsNone(snap["span_days"])
        self.assertEqual(snap["range"], "all")
        self.assertEqual(snap["totals"]["input"], dict(sum=5, observed_days=2))
        self.assertEqual(snap["totals"]["cache_read"], dict(sum=0, observed_days=0))
        self.assertNotIn("private", format_token_export(snap, "json"))
        self.assertEqual(format_token_export(snap, "csv"),
            "\ufeffdate,count,input,output,cache_read,cache_write\n"
            "2026-12-28,1,0,3,,\n2026-12-29,,,,,\n2026-12-30,1,5,,,\n")

    def test_validation(self):
        for invalid in ("=1", "+2", "-3", "@foo", "\tx", "\rx", True, -1, 1.2, "0"):
            source = data()
            source["daily"]["2026-12-28"]["input"] = invalid
            with self.assertRaises(ValueError):
                snapshot_token_export(source, 0, date.today())
        for invalid in ("2026-12-30", "2026-12-30T25:00:00", "2026-12-30T01:02:03+05:65", "=1"):
            with self.assertRaises(ValueError):
                snapshot_token_export(data() | dict(scanned_at=invalid), 7, date.today())
        with self.assertRaises(ValueError):
            snapshot_token_export(data() | dict(daily={"20261230": {}}), 0, date.today())

    def test_atomic_failure(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "existing.csv"
            path.write_bytes(b"original")
            for step in ("fsync", "replace"):
                with patch("token_panel.os." + step, side_effect=OSError("private")):
                    with self.assertRaises(OSError):
                        write_export_file(path, "test", bom=True)
                self.assertEqual(path.read_bytes(), b"original")
                self.assertEqual(list(path.parent.iterdir()), [path])


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pet = QWidget()
        self.pet.preferences = None
        self.addCleanup(self.pet.close)
        self.d = d = TokenDialog(self.pet)
        self.addCleanup(d.close)
        self.addCleanup(d.shutdown)
        d.show()
        self.app.processEvents()
        self.assertFalse(d.export_btn.isEnabled())
        d.loaded(data())
        d.span.setCurrentIndex(3)
        d.loaded(None)
        self.assertTrue(d.export_btn.isEnabled())

    def test_file_bytes(self):
        for fmt in ("csv", "json"):
            path = self.root / ("report." + fmt)
            with patch("token_panel.QFileDialog.getSaveFileName",
                       return_value=(str(path.with_suffix("")), f"{fmt.upper()} (*.{fmt})")):
                self.d.export_btn.click()
            raw = path.read_bytes()
            if fmt == "csv":
                self.assertEqual(raw.count(codecs.BOM_UTF8), 1)
                self.assertTrue(raw.startswith(codecs.BOM_UTF8))
                self.assertNotIn(b"\r", raw)
            else:
                self.assertFalse(raw.startswith(codecs.BOM_UTF8))
                self.assertIsNone(json.loads(raw)["rows"][1]["input"])
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_conflict_and_race(self):
        d = self.d
        path = self.root / "file.json"
        with patch("token_panel.QFileDialog.getSaveFileName", return_value=(str(path), "CSV (*.csv)")):
            d.export()
        self.assertIn("不一致", d.status.text())
        def picker(*args):
            d.scan()
            self.assertFalse(d.export_btn.isEnabled())
            d.poll.stop()
            d.loaded(None)
            return str(path), "JSON (*.json)"
        with patch("token_panel.QFileDialog.getSaveFileName", side_effect=picker), \
                patch("token_panel.QThreadPool.globalInstance"):
            d.export()
        self.assertFalse(path.exists())

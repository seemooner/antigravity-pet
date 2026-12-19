"""V1.2 tests: Token missing-vs-zero semantics, unified HistoryView, and ChatDialog UX."""
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lz4 import block
from PySide6.QtWidgets import QApplication

from chat_dialog import ChatDialog, PROMPT
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from quota_history_view import HistoryView
from token_audit import METRICS, aggregate
from token_panel import (
    TokenDialog,
    format_axis_tick,
    format_cell_value,
    period,
    summarize_period_metric,
)


def _make_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((120, 80, 220, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": [[0, len(chunk), 0, 0, 1, 1, 33]]}
        for name in ("idle", "lift", "hold", "land", "quota", "happy")
    }
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


def _synthetic_token_data():
    today = date.today()
    d0 = today.isoformat()
    d2 = (today - timedelta(days=2)).isoformat()
    d4 = (today - timedelta(days=4)).isoformat()
    daily = {
        d4: {"count": 4, "input": 12400, "output": 2100, "cache_read": 0, "cache_write": 0},
        d2: {"count": 6, "input": 28600, "output": 5400, "cache_read": 0, "cache_write": 1200},
        d0: {"count": 2, "input": 5200, "output": 980, "cache_read": 0, "cache_write": 0},
    }
    return {
        "scope": "local_app_estimate",
        "files": 3,
        "read": 3,
        "failed": 0,
        "unique": 12,
        "repeated_id": 1,
        "copied_events": 0,
        "conflicting_ids": 0,
        "ambiguous_events": 0,
        "unusable": 0,
        "input": 46200 + 300,
        "output": 8480,
        "cache_read": 0,
        "cache_write": 1200,
        "daily": daily,
        "undated": {"count": 1, "input": 300, "output": 0, "cache_read": 0, "cache_write": 0},
        "scanned_at": f"{d0}T12:00:00",
    }


class TokenFormattingHelpersTests(unittest.TestCase):
    def test_missing_vs_zero_formatting_and_axis_ticks(self):
        self.assertEqual(format_cell_value(None, "input"), "—")
        self.assertEqual(format_cell_value({}, "cache_read"), "—")
        self.assertEqual(format_cell_value({"cache_read": 0}, "cache_read"), "0")
        self.assertEqual(format_cell_value({"input": 128400}, "input"), "128,400")

        rows_all_missing = [("2026-12-18", None), ("2026-12-19", None)]
        self.assertEqual(summarize_period_metric(rows_all_missing, "cache_read"), (0, 0))
        rows_observed_zero = [("2026-12-18", None), ("2026-12-19", {"cache_read": 0})]
        self.assertEqual(summarize_period_metric(rows_observed_zero, "cache_read"), (0, 1))
        rows_positive = [("2026-12-18", {"input": 100}), ("2026-12-19", {"input": 250})]
        self.assertEqual(summarize_period_metric(rows_positive, "input"), (350, 2))

        self.assertEqual(format_axis_tick(0), "0")
        self.assertEqual(format_axis_tick(650), "650")
        self.assertEqual(format_axis_tick(1250), "1.2k")
        self.assertEqual(format_axis_tick(128000), "128k")
        self.assertEqual(format_axis_tick(1_500_000), "1.5M")


class UiV12WidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_token_dialog_states_totals_and_missing_vs_zero(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            pet = Pet(MotionPack(pack_dir), preferences=Preferences(root / "prefs.ini"))
            try:
                dialog = TokenDialog(pet)
                dialog.folder = root / "empty"
                self.assertEqual(dialog.total.text(), "—")

                # Empty scan sets clear empty state message.
                dialog.loaded(None)
                self.assertIn("没有可用计数", dialog.status.text())
                self.assertEqual(dialog.total.text(), "—")
                self.assertTrue(dialog.trend.state_message)

                # Loaded synthetic data preserves exact totals and missing-vs-zero semantics.
                data = _synthetic_token_data()
                dialog.loaded(data)
                self.assertEqual(dialog.table.rowCount(), 7)
                # All-time trend values + undated must match total per metric.
                dialog.span.setCurrentIndex(3)
                for idx, key in enumerate(METRICS):
                    dialog.metric_box.setCurrentIndex(idx)
                    self.assertEqual(
                        sum(v for _, v in dialog.trend.values) + data["undated"].get(key, 0),
                        data[key],
                    )
                # Back to 7d cache_read: observed 0 shows "0 Token" in KPI and "0" vs "—" in table.
                dialog.span.setCurrentIndex(1)
                dialog.metric_box.setCurrentIndex(2)
                self.assertEqual(dialog.total.text(), "0 Token")
                texts_col = [dialog.table.item(r, 4).text() for r in range(dialog.table.rowCount())]
                self.assertIn("0", texts_col)
                self.assertIn("—", texts_col)
                self.assertTrue(any(dialog.trend.observed))
                self.assertTrue(any(not flag for flag in dialog.trend.observed))

                # Chart mode switcher defaults to "both" and switches cleanly between line/bar/both.
                self.assertEqual(dialog.trend.chart_mode, "both")
                self.assertTrue(dialog.chart_modes["both"].isChecked())
                dialog.chart_modes["line"].click()
                self.assertEqual(dialog.trend.chart_mode, "line")
                dialog.chart_modes["bar"].click()
                self.assertEqual(dialog.trend.chart_mode, "bar")
                dialog.chart_modes["both"].click()
                self.assertEqual(dialog.trend.chart_mode, "both")

                # Subsequent failed scan keeps prior data and status contains "保留".
                dialog.loaded(None)
                self.assertIs(dialog.data, data)
                self.assertIn("保留", dialog.status.text())
                self.assertEqual(dialog.trend.state_message, "")
            finally:
                pet.close()

    def test_history_view_unified_range_labels(self):
        class _Client:
            history = ()
            history_error = ""
            class state:
                groups = {}
        view = HistoryView(_Client())
        labels = [view.period.itemText(i) for i in range(view.period.count())]
        self.assertEqual(labels, ["近 7 天", "近 30 天", "全部历史"])

    def test_chat_dialog_collapse_stop_retry_bubbles_and_cleanup(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            pet = Pet(MotionPack(pack_dir), preferences=Preferences(root / "prefs.ini"))
            try:
                dialog = ChatDialog(pet)
                self.assertIn("Gemini", dialog.windowTitle())
                self.assertIn("Gemini", PROMPT)
                self.assertNotIn("紫罗兰", dialog.windowTitle())
                self.assertNotIn("紫罗兰", PROMPT)
                # Unconfigured opens expanded with URL focused.
                dialog.open_current()
                self.assertFalse(dialog.conn_panel.isHidden())
                self.assertIn("未配置", dialog.conn_toggle.text())

                # Invalid URL keeps/forces connection panel expanded.
                dialog.conn_toggle.click()
                self.assertTrue(dialog.conn_panel.isHidden())
                dialog.input.setText("你好")
                dialog.send()
                self.assertFalse(dialog.conn_panel.isHidden())

                # Configured opens collapsed.
                dialog.url.setText("http://127.0.0.1:9000/v1")
                dialog.model.setText("local-demo")
                dialog.key.setText("temp-key")
                dialog.hide()
                # hideEvent clears key & history but keeps url/model for session convenience.
                self.assertEqual(dialog.key.text(), "")
                self.assertEqual(dialog.history, [])
                dialog.open_current()
                self.assertTrue(dialog.conn_panel.isHidden())
                self.assertIn("已配置", dialog.conn_toggle.text())

                # Busy state swaps submit <-> cancel cleanly.
                self.assertFalse(dialog.submit.isHidden())
                self.assertTrue(dialog.cancel.isHidden())
                dialog.busy(True)
                self.assertTrue(dialog.submit.isHidden())
                self.assertFalse(dialog.submit.isEnabled())
                self.assertFalse(dialog.cancel.isHidden())
                self.assertTrue(dialog.cancel.isEnabled())
                dialog.busy(False)
                self.assertFalse(dialog.submit.isHidden())
                self.assertTrue(dialog.cancel.isHidden())

                # Bubble HTML escapes dangerous markup while keeping plain text readable.
                dialog.history = [
                    {"role": "user", "content": "<b>hi</b>"},
                    {"role": "assistant", "content": "好呀，一起看记录"},
                ]
                dialog.render_transcript()
                plain = dialog.transcript.toPlainText()
                self.assertIn("Gemini", plain)
                self.assertNotIn("紫罗兰", plain)
                self.assertIn("<b>hi</b>", plain)
                self.assertIn("好呀，一起看记录", plain)
                self.assertIn("&lt;b&gt;hi&lt;/b&gt;", dialog.transcript.toHtml())

                # Changing URL clears key and history.
                dialog.key.setText("secret-token")
                dialog.url.setText("https://example.invalid/v1")
                self.assertEqual(dialog.key.text(), "")
                self.assertEqual(dialog.history, [])
                self.assertTrue(dialog.retry.isHidden())
            finally:
                pet.close()


if __name__ == "__main__":
    unittest.main()

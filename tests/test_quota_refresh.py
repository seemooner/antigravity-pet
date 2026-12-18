"""Regression coverage for AG CLI updates during long desktop sessions."""
from datetime import datetime, UTC
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from quota_client import QuotaClient
from quota_contract import QuotaState
from quota_history import read_history
from quota_timeline import query_timeline
from dock_quota import DockQuota


def payload(fraction=1, **fields):
    bucket = dict(window="weekly", remaining_fraction=fraction, **fields)
    return json.dumps({"groups": [{"name": "Test", "buckets": [bucket]}]})


class RefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_full_without_reset_and_invalid_data(self):
        state = QuotaState()
        self.assertTrue(state.refresh(payload))
        self.assertIsNone(state.groups["Test"][0].resets_at)
        self.assertEqual(DockQuota.local_time(None), "未提供")
        original = state.groups, state.updated_at
        for bad in [payload(.7), payload(.3, reset_time=None),
                    payload(reset_time="bad"), payload(reset_time="2026-01-01")]:
            self.assertFalse(state.refresh(lambda: bad))
            self.assertEqual((state.groups, state.updated_at), original)

    def test_retry_cannot_reschedule_itself(self):
        with tempfile.TemporaryDirectory() as folder:
            client = QuotaClient(None, history_path=Path(folder) / "isolated.json",
                                 executable=sys.executable)
            try:
                self.assertEqual(QuotaClient.RETRY_DELAYS_MS, (30_000, 60_000, 120_000))
                self.assertEqual(client.retry.interval(), 30_000)
                with patch.object(client, "_launch"):
                    client.refresh()
                    client._finish("read_failed")
                    self.assertTrue(client.retry.isActive())
                    self.assertEqual(client.retry.interval(), 30_000)
                    client._retry_once()
                    client._finish("read_failed")
                    self.assertTrue(client.retry.isActive())
                    self.assertEqual(client.retry.interval(), 60_000)
                    client._retry_once()
                    client._finish("read_failed")
                    self.assertTrue(client.retry.isActive())
                    self.assertEqual(client.retry.interval(), 120_000)
                    client._retry_once()
                    client._finish("read_failed")
                    self.assertFalse(client.retry.isActive())
                    self.assertTrue(client.periodic.isActive())
                    client.refresh()
                    client._finish("timeout")
                    self.assertTrue(client.retry.isActive())
                    self.assertEqual(client.retry.interval(), 30_000)
            finally:
                client.close()
            self.assertFalse(client.retry.isActive())

    def test_upgrade_retry_and_history(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "AntigravityPet"
            base.mkdir()
            old = base / "quota-history.json"
            stamp = "2026-01-01T00:00:00Z"
            old.write_text(json.dumps({"version": 1, "snapshots": [
                {"captured_at": stamp, "groups": {"Test": [
                    {"window": "weekly", "remaining_fraction": .2, "resets_at": stamp}]}}
            ]}))
            original = old.read_bytes()
            with patch("quota_client.QStandardPaths.writableLocation", return_value=folder):
                client = QuotaClient(None, executable=sys.executable)
            self.assertEqual(client.state.status, "cached")
            client.retry.setInterval(25)
            launch = client._launch
            commands = []
            replies = iter(["1.5.14", payload(.3), "1.5.30", payload()])
            def fake(stage, program, args):
                commands.append(args)
                launch(stage, sys.executable, ["-c", f"print({next(replies)!r})"])
            loop = QEventLoop()
            watchdog = QTimer()
            watchdog.setSingleShot(True)
            watchdog.timeout.connect(loop.quit)
            states = []
            def changed():
                if not client.busy:
                    states.append((client.state.status, len(client.history)))
                    if client.state.status == "fresh":
                        loop.quit()
            client.changed.connect(changed)
            try:
                with patch.object(client, "_launch", side_effect=fake):
                    watchdog.start(10000)
                    self.assertTrue(client.refresh())
                    self.assertFalse(client.refresh())
                    loop.exec()
                self.assertEqual(commands, [["--version"], ["--output-format", "json", "--print", "/usage"],
                                            ["--version"], ["usage", "--json"]])
                self.assertEqual(states, [("unsupported_response", 1), ("fresh", 2)])
                self.assertFalse(client.retry.isActive())
                self.assertEqual(old.read_bytes(), original)
                history = read_history(client.history_path)
                self.assertEqual(len(history), 2)
                result = query_timeline(history, group="Test", window="weekly",
                                        period="all", display_tz=UTC, now=datetime.now(UTC))
                self.assertIsNone(result.points[-1].resets_at)
                self.assertEqual(result.points[-1].remaining_fraction, 1)
            finally:
                watchdog.stop()
                client.close()

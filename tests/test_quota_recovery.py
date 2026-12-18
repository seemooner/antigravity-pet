"""Exercise CLI faults without reading credentials or changing host connectivity."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from quota_client import QuotaClient, failure_kind


class QuotaRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "history.json"
        self.client = QuotaClient(None, executable=sys.executable, history_path=self.path)
        self.addCleanup(self.client.close)

    def test_missing_cli_rediscovered_and_temp_recreated(self):
        c = self.client
        c._override = None
        with patch("quota_client.shutil.which", return_value=None):
            self.assertFalse(c.refresh())
        self.assertEqual(c.diagnostic["reason"], "cli_missing")
        self.assertTrue(c.retry.isActive())
        with patch("quota_client.shutil.which", return_value=sys.executable), patch.object(c, "_launch") as launch, patch.object(c.work, "isValid", return_value=False):
            c._retry_once()
        launch.assert_called_once_with("version",sys.executable,["--version"])
        self.assertTrue(c.diagnostic["temp_recreated"])
        self.assertEqual(c.diagnostic["attempt"], "retry")

    def test_disabled_auto_refresh(self):
        c = self.client
        c.periodic.stop()
        with patch.object(c, "_launch"):
            c.refresh()
            c._finish("offline")
        self.assertFalse(c.retry.isActive())

    def test_sign_in_and_unknown(self):
        self.assertEqual(failure_kind(b"401 Unauthorized"), "signed_out")
        self.assertEqual(failure_kind(b"unexpected"), "read_failed")
        self.assertEqual(failure_kind(b"getaddrinfo failed"), "offline")

    def simulate(self, replies, goal):
        c = self.client
        c.retry.setInterval(30)
        launch = c._launch
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        states = []
        def finished():
            if not c.busy:
                states.append((c.state.status, c.version, dict(c.diagnostic)))
                if len(states) >= goal:
                    loop.quit()
        c.changed.connect(finished)
        def fake(stage, program, args):
            launch(stage, sys.executable, ["-c", next(replies)])
        with patch.object(c, "_launch", side_effect=fake):
            timer.start(8000)
            c.refresh()
            loop.exec()
            timer.stop()
        self.assertEqual(len(states),goal)
        self.assertNotIn("sensitive", json.dumps(states))
        return states

    def test_network_exit_then_success(self):
        usage = json.dumps({"groups":[{"name":"fixture","buckets":[{"remaining_fraction":1,"window":"weekly"}]}]})
        v = "print('1.5.31')"
        err = "import sys;print('no such host sensitive',file=sys.stderr);sys.exit(7)"
        a, b = self.simulate(iter([v,err,v,f"print({usage!r})"]), 2)
        self.assertEqual(a[0], "offline")
        self.assertEqual(a[2]["stage"],"usage")
        self.assertEqual(a[2]["exit_code"],7)
        self.assertTrue(a[2]["retry_scheduled"])
        self.assertEqual(b[0],"fresh")
        self.assertEqual(b[2]["attempt"],"retry")
        self.assertEqual(len(self.client.history),1)

    def test_version_output_redacted(self):
        result, = self.simulate(iter(["print('sensitive')"]), 1)
        self.assertIsNone(result[1])
        self.assertEqual(result[2]["reason"],"invalid_version")
        self.assertFalse(self.path.exists())

    def test_auth_stops_extra_retry(self):
        result, = self.simulate(iter(["print('1.5.31')","print('login required sensitive')"]), 1)
        self.assertEqual(result[0],"signed_out")
        self.assertFalse(result[2]["retry_scheduled"])

    def test_boot_network_and_auth_markers(self):
        for marker in (
            b"dial tcp 127.0.0.1:443: connectex: connection refused",
            b"proxyconnect tcp: EOF",
            b"context deadline exceeded",
            b"net/http: TLS handshake timeout",
            b"unexpected EOF",
        ):
            with self.subTest(marker=marker):
                self.assertEqual(failure_kind(marker), "offline")
        for marker in (b"Token expired", b"Please sign in again", b"please log in"):
            with self.subTest(marker=marker):
                self.assertEqual(failure_kind(marker), "signed_out")

    def test_stderr_noise_falls_back_to_stdout_classification(self):
        v = "print('1.5.32')"
        usage_err = "import sys;print('warning sensitive',file=sys.stderr);print('dial tcp sensitive');sys.exit(1)"
        result, = self.simulate(iter([v, usage_err]), 1)
        self.assertEqual(result[0], "offline")
        self.assertTrue(result[2]["retry_scheduled"])

    def test_progressive_retry_recovery_and_reset(self):
        usage = json.dumps({"groups": [{"name": "fixture", "buckets": [{"remaining_fraction": 1, "window": "weekly"}]}]})
        v = "print('1.5.32')"
        fail = "import sys;print('dial tcp sensitive',file=sys.stderr);sys.exit(1)"
        states = self.simulate(iter([v, fail, v, fail, v, f"print({usage!r})"]), 3)
        self.assertEqual([s[0] for s in states], ["offline", "offline", "fresh"])
        self.assertEqual(states[0][2]["attempt"], "initial")
        self.assertEqual(states[0][2]["retry_index"], 0)
        self.assertEqual(states[1][2]["attempt"], "retry")
        self.assertEqual(states[1][2]["retry_index"], 1)
        self.assertEqual(states[2][2]["attempt"], "retry")
        self.assertEqual(states[2][2]["retry_index"], 2)
        self.assertEqual(self.client._retry_index, 0)
        self.assertFalse(states[2][2]["retry_scheduled"])

    def test_stage_timeouts_and_diagnostic_elapsed(self):
        c = self.client
        self.assertEqual(c._version_timeout_ms, 10_000)
        self.assertEqual(c._usage_timeout_ms, 30_000)
        with patch.object(c.process, "start"):
            c.refresh()
            self.assertEqual(c.deadline.interval(), 10_000)
            c._launch("usage", sys.executable, ["usage", "--json"])
            self.assertEqual(c.deadline.interval(), 30_000)
            c._finish("fresh")
            self.assertIn("stage_elapsed_ms", c.diagnostic)
            self.assertGreaterEqual(c.diagnostic["stage_elapsed_ms"], 0)

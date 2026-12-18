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

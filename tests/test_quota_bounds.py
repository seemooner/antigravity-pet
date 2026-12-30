import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication

from quota_client import MAX_STDOUT_BYTES, QuotaClient


class OutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.c = QuotaClient(None, executable=sys.executable, history_path=Path(folder.name)/"q.json")
        self.addCleanup(self.c.close)
        self.events = []
        self.c.changed.connect(lambda: self.events.append(self.c.stage))

    def test_both_limits_and_split_utf8_tail(self):
        c = self.c
        payload = json.dumps({"groups": [{"name": "猫", "buckets": [
            {"window": "weekly", "remaining_fraction": 1}]}]}, ensure_ascii=False).encode()
        with patch.object(c.process, "start"), \
                patch.object(c, "_record_success") as save:
            c.refresh()
            for raw in (b"1.5.22", payload):
                pending = bytearray(raw.ljust(MAX_STDOUT_BYTES))
                cut = raw.index("猫".encode()) + 1 if raw == payload else 2

                def read(n):
                    chunk = pending[:n]
                    del pending[:n]
                    return chunk
                tail = pending[cut:]
                del pending[cut:]
                with (patch.object(c.process, "bytesAvailable", side_effect=lambda: len(pending)),
                      patch.object(c.process, "read", side_effect=read)):
                    c._drain_output()
                    self.assertEqual(c._stdout, raw[:cut])
                    pending.extend(tail)
                    c._finished(0, QProcess.NormalExit)
                    self.assertFalse(pending)
            self.assertIn("猫", c.state.groups)
            save.assert_called_once()
            self.assertEqual(self.events, ["version", "usage", None])

    def test_one_byte_over_kill_and_late_finish(self):
        c = self.c
        for stage in ("version", "usage"):
            with self.subTest(stage=stage), \
                patch.object(c.process, "start"), \
                patch.object(c.process, "state", return_value=QProcess.Running), \
                patch.object(c.process, "kill") as kill, \
                patch.object(c.process, "bytesAvailable", return_value=1), \
                patch.object(c.process, "read", return_value=b"x") as read:
                self.events.clear()
                c.allow_retry = True
                c._launch(stage, sys.executable, [])
                self.assertFalse(c._stdout_overflow)
                c._stdout.extend(b"x" * MAX_STDOUT_BYTES)
                kill.side_effect = lambda: self.assertTrue(c._stdout_overflow)
                c._drain_output()
                read.assert_called_once_with(1)
                kill.assert_called_once()
                c._error(QProcess.Crashed)
                c._finished(1, QProcess.CrashExit)
                c._finished(1, QProcess.CrashExit)
                self.assertEqual(c.state.status, "unsupported_response")
                self.assertEqual(self.events, [stage, None])
                self.assertFalse(c.history_path.exists())
                self.assertTrue(c.retry.isActive())

    def test_reentrant_close(self):
        self.c.changed.connect(self.c.close)
        with patch.object(self.c.process, "start") as start:
            self.c.refresh()
            start.assert_not_called()
        self.check_closed()

    def test_running_close(self):
        self.c._launch("usage", sys.executable, ["-c", "import time; time.sleep(10)"])
        self.assertTrue(self.c.process.waitForStarted(3000))
        self.c.close()
        self.assertEqual(self.c.process.state(), QProcess.NotRunning)
        self.check_closed()

    def test_real_subprocess_chunked_utf8_tail_and_overflow(self):
        from PySide6.QtCore import QEventLoop, QTimer

        def wait_done(client):
            loop = QEventLoop()
            guard = QTimer()
            guard.setSingleShot(True)
            guard.timeout.connect(loop.quit)
            guard.start(5000)

            def check():
                if not client.busy:
                    loop.quit()

            client.changed.connect(check)
            try:
                if client.busy:
                    loop.exec()
            finally:
                client.changed.disconnect(check)
                guard.stop()
            self.assertFalse(client.busy)

        # 1. Real subprocess emits multi-byte UTF-8 split across chunks + tail on exit.
        chunked_code = (
            "import json, sys, time; "
            "b = json.dumps({'groups':[{'name':'猫娘','buckets':[{'window':'weekly','remaining_fraction':0.75,'reset_time':'2026-12-31T00:00:00Z'}]}]}, "
            "ensure_ascii=False).encode('utf-8'); "
            "cut = b.index('猫'.encode('utf-8')) + 1; "
            "sys.stdout.buffer.write(b[:cut]); sys.stdout.buffer.flush(); time.sleep(0.05); "
            "sys.stdout.buffer.write(b[cut:]); sys.stdout.buffer.flush()"
        )
        self.c._launch("usage", sys.executable, ["-u", "-c", chunked_code])
        wait_done(self.c)
        self.assertEqual(self.c.state.status, "fresh")
        self.assertIn("猫娘", self.c.state.groups)

        # 2. Real subprocess emits > MAX_STDOUT_BYTES; must terminate and classify as unsupported_response.
        overflow_code = (
            f"import sys; sys.stdout.buffer.write(b'a' * ({MAX_STDOUT_BYTES} + 4096)); "
            "sys.stdout.buffer.flush()"
        )
        self.c._launch("usage", sys.executable, ["-u", "-c", overflow_code])
        wait_done(self.c)
        self.assertEqual(self.c.state.status, "unsupported_response")
        self.assertTrue(self.c._stdout_overflow)

    def check_closed(self):
        c = self.c
        self.assertFalse(c.refresh())
        c._finished(0, QProcess.NormalExit)
        c._error(QProcess.FailedToStart)
        self.assertFalse(any(t.isActive() for t in (c.periodic, c.deadline, c.retry)))
        self.assertEqual(len(self.events), 1)

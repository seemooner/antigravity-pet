from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QCoreApplication, QLockFile
from PySide6.QtTest import QTest

from instance_guard import Instance, LaunchResult


class InstanceGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_acquire_lock_conflict_and_release(self):
        with TemporaryDirectory() as tmp:
            profile = Path(tmp) / "settings.ini"
            with patch("instance_guard.QLocalServer") as server_cls:
                srv1 = MagicMock()
                srv1.listen.return_value = True
                srv2 = MagicMock()
                server_cls.side_effect = [srv1, srv2]

                first = Instance(profile)
                self.assertTrue(first.acquire())
                srv1.listen.assert_called_once_with(first.name)
                self.assertTrue((Path(tmp) / "settings.ini.instance.lock").exists())

                # Second instance sees LockFailedError and never attempts listen().
                second = Instance(profile)
                self.assertEqual(first.name, second.name)
                self.assertFalse(second.acquire())
                srv2.listen.assert_not_called()

                first.close()
                srv1.close.assert_called_once()

                srv3 = MagicMock()
                srv3.listen.return_value = True
                server_cls.side_effect = [srv3]
                third = Instance(profile)
                self.assertTrue(third.acquire())
                third.close()

    def test_listen_failure_unlocks_and_raises_oserror(self):
        with TemporaryDirectory() as tmp:
            profile = Path(tmp) / "settings.ini"
            with patch("instance_guard.QLocalServer") as server_cls:
                srv = MagicMock()
                srv.listen.return_value = False
                server_cls.return_value = srv

                inst = Instance(profile)
                with patch.object(inst.lock, "unlock", wraps=inst.lock.unlock) as unlock:
                    with self.assertRaisesRegex(OSError, "activation channel"):
                        inst.acquire()
                    unlock.assert_called_once()

    def test_lock_system_error_raises_oserror(self):
        with TemporaryDirectory() as tmp:
            profile = Path(tmp) / "settings.ini"
            with patch("instance_guard.QLocalServer"):
                inst = Instance(profile)
                with patch.object(inst.lock, "tryLock", return_value=False), \
                     patch.object(inst.lock, "error", return_value=QLockFile.PermissionError):
                    with self.assertRaisesRegex(OSError, "Cannot lock"):
                        inst.acquire()

    def test_notify_and_attach_drain_pending_connections(self):
        with TemporaryDirectory() as tmp:
            profile = Path(tmp) / "settings.ini"
            with patch("instance_guard.QLocalServer") as server_cls, \
                 patch("instance_guard.QLocalSocket") as socket_cls, \
                 patch("instance_guard.QTimer.singleShot") as single_shot:
                srv = MagicMock()
                peer1, peer2 = MagicMock(), MagicMock()
                srv.hasPendingConnections.side_effect = [True, True, False]
                srv.nextPendingConnection.side_effect = [peer1, peer2]
                server_cls.return_value = srv

                inst = Instance(profile)
                calls = []
                inst.attach(lambda: calls.append("activated"))
                single_shot.assert_called_once()
                # Trigger the connected slot directly and verify all queued peers drain.
                slot = srv.newConnection.connect.call_args.args[0]
                slot()
                self.assertEqual(calls, [])
                for peer in (peer1, peer2):
                    peer.read.return_value = b"\x02"
                    peer.readyRead.connect.call_args.args[0]()
                    self.assertEqual([call.args for call in peer.write.call_args_list], [(b"\x01",), (b"\x03",)])
                    peer.disconnectFromServer.assert_called_once()
                    peer.disconnected.connect.assert_called_once_with(peer.deleteLater)
                self.assertEqual(calls, ["activated", "activated"])

                sock_ok = MagicMock()
                sock_ok.waitForConnected.return_value = True
                sock_fail = MagicMock()
                sock_fail.waitForConnected.return_value = False
                sock_ok.bytesAvailable.return_value = 0
                sock_ok.waitForReadyRead.return_value = True
                sock_ok.read.side_effect = [b"\x01", b"\x03"]
                sock_ok.write.return_value = 1
                no_ack = MagicMock()
                no_ack.waitForConnected.return_value = True
                no_ack.bytesAvailable.return_value = 0
                no_ack.waitForReadyRead.return_value = False
                socket_cls.side_effect = [sock_ok, sock_fail, no_ack]

                self.assertTrue(inst.notify())
                sock_ok.connectToServer.assert_called_once_with(inst.name)
                sock_ok.disconnectFromServer.assert_called_once()
                self.assertFalse(inst.notify())
                self.assertFalse(inst.notify())

    def test_real_local_socket_ack_and_timeout_keep_one_owner(self):
        code = ("import sys; from PySide6.QtCore import QCoreApplication; "
                "from instance_guard import Instance; app = QCoreApplication([]); "
                "print(Instance(sys.argv[1]).start().name)")
        with TemporaryDirectory() as tmp:
            profile = Path(tmp) / "isolated.ini"
            first = Instance(profile)
            self.assertIs(first.start(), LaunchResult.PRIMARY)
            try:
                for expected in (LaunchResult.UNREACHABLE, LaunchResult.ACTIVATED):
                    calls = []
                    if expected is LaunchResult.ACTIVATED:
                        first.attach(lambda: calls.append("activated"))
                    with subprocess.Popen([sys.executable, "-B", "-c", code, str(profile)],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
                        deadline = time.monotonic() + 8
                        while child.poll() is None and time.monotonic() < deadline:
                            QTest.qWait(10)
                        if child.poll() is None:
                            child.kill()
                        stdout, stderr = child.communicate()
                        self.assertEqual(child.returncode, 0, stderr)
                        self.assertEqual(stdout.strip(), expected.name)
                    if expected is LaunchResult.ACTIVATED:
                        self.assertEqual(calls, ["activated"])
            finally:
                first.close()

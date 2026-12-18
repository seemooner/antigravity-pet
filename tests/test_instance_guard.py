from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QCoreApplication, QLockFile

from instance_guard import Instance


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
                self.assertEqual(calls, ["activated", "activated"])
                peer1.close.assert_called_once()
                peer1.deleteLater.assert_called_once()
                peer2.close.assert_called_once()
                peer2.deleteLater.assert_called_once()

                sock_ok = MagicMock()
                sock_ok.waitForConnected.return_value = True
                sock_fail = MagicMock()
                sock_fail.waitForConnected.return_value = False
                socket_cls.side_effect = [sock_ok, sock_fail]

                self.assertTrue(inst.notify())
                sock_ok.connectToServer.assert_called_once_with(inst.name)
                sock_ok.disconnectFromServer.assert_called_once()
                self.assertFalse(inst.notify())

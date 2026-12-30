"""One interactive window per canonical preferences file."""
from enum import Enum, auto
import hashlib
import os
from pathlib import Path
from PySide6.QtCore import QElapsedTimer, QLockFile, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class LaunchResult(Enum):
    PRIMARY = auto()
    ACTIVATED = auto()
    UNREACHABLE = auto()


_READY, _WAKE, _ACTIVATED = b"\x01", b"\x02", b"\x03"
_ACTIVATION_TIMEOUT_MS = 1200


class Instance:
    def __init__(self, profile):
        path = Path(profile).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.name = "AntigravityPet-" + hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()
        self.lock = QLockFile(str(path.with_name(path.name + ".instance.lock")))
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.UserAccessOption)

    def acquire(self):
        if not self.lock.tryLock(0):
            if self.lock.error() != QLockFile.LockFailedError:
                raise OSError("Cannot lock the desktop pet profile")
            return False
        if not self.server.listen(self.name):
            self.lock.unlock()
            raise OSError("Cannot create the desktop pet activation channel")
        return True

    def start(self):
        if self.acquire():
            return LaunchResult.PRIMARY
        return LaunchResult.ACTIVATED if self.notify() else LaunchResult.UNREACHABLE

    def notify(self):
        socket = QLocalSocket()
        timer = QElapsedTimer()
        timer.start()
        socket.connectToServer(self.name)
        try:
            if not socket.waitForConnected(_ACTIVATION_TIMEOUT_MS):
                return False
            if self.receive(socket, timer) != _READY or socket.write(_WAKE) != 1:
                return False
            socket.flush()
            return self.receive(socket, timer) == _ACTIVATED
        finally:
            socket.disconnectFromServer()

    @staticmethod
    def receive(socket, timer):
        remaining = max(0, _ACTIVATION_TIMEOUT_MS - timer.elapsed())
        if socket.bytesAvailable() or socket.waitForReadyRead(remaining):
            return bytes(socket.read(1))
        return b""

    def attach(self, callback):
        def activate(peer):
            try:
                if bytes(peer.read(1)) == _WAKE:
                    callback()
                    peer.write(_ACTIVATED)
            finally:
                peer.disconnectFromServer()

        def drain():
            while self.server.hasPendingConnections():
                peer = self.server.nextPendingConnection()
                if peer.state() == QLocalSocket.UnconnectedState:
                    peer.deleteLater()
                    continue
                peer.disconnected.connect(peer.deleteLater)
                peer.readyRead.connect(lambda peer=peer: activate(peer))
                # Wait for a live client to answer before showing the window.
                peer.write(_READY)
                QTimer.singleShot(_ACTIVATION_TIMEOUT_MS, peer, peer.disconnectFromServer)
        self.server.newConnection.connect(drain)
        QTimer.singleShot(0, drain)

    def close(self):
        self.server.close()
        self.lock.unlock()

"""One interactive window per canonical preferences file."""
import hashlib
import os
from pathlib import Path
from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket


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

    def notify(self):
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(1200):
            socket.disconnectFromServer()
            return True
        return False

    def attach(self, callback):
        def drain():
            while self.server.hasPendingConnections():
                peer = self.server.nextPendingConnection()
                peer.close()
                peer.deleteLater()
                callback()
        self.server.newConnection.connect(drain)
        QTimer.singleShot(0, drain)

    def close(self):
        self.server.close()
        self.lock.unlock()

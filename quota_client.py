"""Read AG quota in a single bounded background process, owned by the Qt UI."""
import re
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QProcess, QStandardPaths, QTemporaryDir, QTimer, Signal

from quota_contract import QuotaState
from quota_history import read_history, record_refresh


def usage_arguments(version):
    if version == "1.5.14":
        return ["--output-format", "json", "--print", "/usage"]
    if re.fullmatch(r"\d+\.\d+\.\d+", version):
        if tuple(map(int, version.split("."))) >= (1, 5, 22):
            return ["usage", "--json"]
    raise ValueError("Unsupported AG CLI version")


def failure_kind(raw):
    """Map CLI hints to constants. Never copy command output to logs or UI."""
    text = raw.lower()
    if any(marker in text for marker in (b"not logged in", b"unauthenticated", b"login required",
                                        b"invalid_grant", b"401 unauthorized")):
        return "signed_out"
    if any(marker in text for marker in (b"network is unreachable", b"connection refused",
            b"connection reset", b"no such host", b"i/o timeout", b"getaddrinfo failed",
            b"network is down", b"failed to connect", b"temporary failure in name resolution")):
        return "offline"
    return "read_failed"


class QuotaClient(QObject):
    changed = Signal()

    def __init__(self, parent, *, executable=None, timeout_ms=20_000, history_path=None):
        super().__init__(parent)
        self._override = executable
        self.executable = executable
        self.allow_retry = False
        self.diagnostic = {}
        self._stderr = bytearray()
        self.state = QuotaState()
        app_data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
        self.history_path = (Path(history_path) if history_path is not None
                             else Path(app_data) / "AntigravityPet" / "quota-history-v2.json")
        self.legacy_path = (self.history_path.with_name("quota-history.json")
                            if history_path is None else None)
        self.history = ()
        self.history_error = ""
        self._restore_history()
        self.version = None
        self.stage = None
        self.timed_out = False
        self.work = QTemporaryDir()
        self.process = QProcess(self)
        self.process.setWorkingDirectory(self.work.path())
        self.process.setStandardInputFile(QProcess.nullDevice())
        self.process.readyReadStandardError.connect(self._drain_error)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(timeout_ms)
        self.deadline.timeout.connect(self._timeout)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.setInterval(60_000)
        self.retry.timeout.connect(self._retry_once)
        self.periodic = QTimer(self)
        self.periodic.setInterval(300_000)
        self.periodic.timeout.connect(self.refresh)
        self.periodic.start()

    @property
    def busy(self):
        return self.stage is not None

    def _retry_once(self):
        self.refresh(allow_retry=False)

    def refresh(self, *, allow_retry=True):
        if self.busy:
            return False
        self.retry.stop()
        self.allow_retry = allow_retry
        self.version = None
        self.started = time.monotonic()
        self.diagnostic = {"attempt": "initial" if allow_retry else "retry"}
        self.executable = self._override or shutil.which("agy.exe") or shutil.which("agy")
        if not self.executable:
            self._finish("unavailable", "cli_missing")
            return False
        if not self.work.isValid() or not Path(self.work.path()).is_dir():
            self.work = QTemporaryDir()
            if not self.work.isValid():
                self._finish("unavailable", "temp_unavailable")
                return False
            self.process.setWorkingDirectory(self.work.path())
            self.diagnostic["temp_recreated"] = True
        self._launch("version", self.executable, ["--version"])
        return True

    def _launch(self, stage, program, args):
        self._stderr.clear()
        self.stage = stage
        self.timed_out = False
        self.changed.emit()
        self.deadline.start()
        self.process.start(program, args)

    def _usage(self):
        try:
            args = usage_arguments(self.version)
        except ValueError:
            self._finish("unsupported_version")
        else:
            self._launch("usage", self.executable, args)

    def _drain_error(self):
        chunk = bytes(self.process.readAllStandardError())
        self._stderr.extend(chunk[:8192-len(self._stderr)])

    def _timeout(self):
        self.timed_out = True
        self.process.kill()

    def _error(self, error):
        if error == QProcess.FailedToStart and self.busy:
            self._finish("unavailable", "start_failed")

    def _finished(self, code, exit_status):
        stdout = bytes(self.process.readAllStandardOutput())
        self._drain_error()
        kind = failure_kind(self._stderr or stdout[:8192])
        self._stderr.clear()
        if not self.busy:
            return
        self.diagnostic["exit_code"] = code
        if self.timed_out:
            self._finish("timeout")
        elif exit_status != QProcess.NormalExit:
            self._finish("read_failed", "process_crashed")
        elif code != 0:
            self._finish(kind, "nonzero_exit")
        elif self.stage == "version":
            version = stdout.decode("utf-8", errors="replace").strip()
            if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version):
                self._finish("unsupported_version", "invalid_version")
                return
            self.version = version
            self.diagnostic.pop("exit_code", None)
            self._usage()
        else:
            if self.state.refresh(lambda: stdout):
                self._record_success()
            elif kind in ("offline", "signed_out"):
                self._finish(kind, "cli_error")
                return
            self._finish(self.state.status)

    def _restore_history(self):
        try:
            path = self.history_path
            if self.legacy_path and not path.exists():
                path = self.legacy_path
            self.history = read_history(path)
        except (ValueError, OSError):
            self.history_error = "历史读取失败"
            return
        if self.history:
            latest = self.history[-1]
            self.state.groups = dict(latest.groups)
            self.state.updated_at = latest.captured_at
            self.state.status = "cached"

    def _record_success(self):
        lock = QLockFile(str(self.history_path) + ".lock")
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            if not lock.tryLock(0):
                self.history_error = "历史文件正被使用，未保存本次读数"
                return
            try:
                record_refresh(self.history_path, self.state, refresh_succeeded=True,
                               seed=self.history if self.legacy_path else ())
                self.history = read_history(self.history_path)
                self.history_error = ""
            finally:
                lock.unlock()
        except (ValueError, OSError):
            self.history_error = "历史写入失败"

    def _finish(self, status, reason=None):
        self.diagnostic.update(stage=self.stage or "prepare", reason=reason or status,
                               elapsed_ms=round((time.monotonic()-self.started)*1000))
        self.deadline.stop()
        self.stage = None
        self.state.status = status
        if self.allow_retry and self.periodic.isActive() and status in (
                "timeout", "read_failed", "unsupported_response", "offline", "unavailable"):
            self.retry.start()
        self.diagnostic["retry_scheduled"] = self.retry.isActive()
        self.changed.emit()

    def close(self):
        self.retry.stop()
        self.periodic.stop()
        self.deadline.stop()
        self.stage = None
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)

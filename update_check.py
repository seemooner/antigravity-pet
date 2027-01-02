"""Manual release checks. Parsing is usable without importing Qt."""
from dataclasses import dataclass
from datetime import date
import json
import math
import re

RELEASES_API_URL = "https://api.github.com/repos/seemooner/antigravity-pet/releases?per_page=10"
RELEASES_PAGE_URL = "https://github.com/seemooner/antigravity-pet/releases"
RELEASE_TAG_BASE_URL = RELEASES_PAGE_URL + "/tag/"
MAX_RESPONSE_BYTES = 256 * 1024
REQUEST_TIMEOUT_MS = 10_000
CHECK_WINDOW_COUNT = 10
NUM = r"(0|[1-9][0-9]{0,4})"
TAG = re.compile(rf"v?{NUM}\.{NUM}\.{NUM}(?:-(alpha|beta|rc)\.{NUM})?")


class UpdateCheckError(ValueError):
    pass


@dataclass(frozen=True)
class Version:
    tag: str
    rank: tuple


@dataclass(frozen=True)
class Result:
    status: str
    tag: str = ""
    published: str = ""

    @property
    def url(self):
        return RELEASE_TAG_BASE_URL + parse_version(self.tag).tag if self.tag else RELEASES_PAGE_URL


def parse_version(raw):
    match = TAG.fullmatch(raw) if isinstance(raw, str) and raw.isascii() else None
    if not match:
        raise UpdateCheckError()
    major, minor, patch, stage, number = match.groups()
    rank = (int(major), int(minor), int(patch), ("alpha", "beta", "rc", None).index(stage), int(number or 0))
    return Version(raw, rank)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise UpdateCheckError()
    return obj


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise UpdateCheckError()
    return number


def published(value):
    if isinstance(value, str) and re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T|$)", value):
        try:
            return date.fromisoformat(value[:10]).isoformat()
        except ValueError:
            pass
    return ""


def parse_releases(raw_bytes, current_version, current_channel="stable"):
    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) > MAX_RESPONSE_BYTES:
        raise UpdateCheckError()
    try:
        rows = json.loads(raw_bytes.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=finite, parse_float=finite)
    except (ValueError, RecursionError, OverflowError):
        raise UpdateCheckError() from None
    if not isinstance(rows, list) or len(rows) > CHECK_WINDOW_COUNT:
        raise UpdateCheckError()
    current = parse_version(current_version).rank
    latest = {}
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("draft")) is not bool
                or type(row.get("prerelease")) is not bool):
            raise UpdateCheckError()
        if row["draft"]:
            continue
        version = parse_version(row.get("tag_name"))
        pre = row["prerelease"]
        if pre != (version.rank[3] != 3):
            raise UpdateCheckError()
        if pre not in latest or latest[pre][0].rank < version.rank:
            latest[pre] = version, published(row.get("published_at"))
    if not latest:
        return Result("no_release")
    for pre, status in ((False, "update_available"), (True, "prerelease_available")):
        if pre in latest:
            candidate, when = latest[pre]
            if candidate.rank > current or (not pre and current_channel == "beta" and candidate.rank == current):
                return Result(status, candidate.tag, when)
    return Result("up_to_date")


MESSAGES = dict(initial="点击「立即检查」后才会连接 GitHub。",
                checking="正在查询官方发布…", no_release="未找到公开发布。",
                update_available="有新的正式版", prerelease_available="有新的测试版",
                up_to_date="检查范围内没有更新版本。", timeout="检查超时，请稍后重试。",
                error="检查失败，请稍后重试。", cancelled="已取消检查。")


def __getattr__(name):
    if name != "UpdateDialog":
        raise AttributeError(name)
    from PySide6.QtCore import QTimer, QUrl, Qt
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest
    from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
    import diagnostics
    from star_card_style import card_style

    class UpdateDialog(QDialog):
        def __init__(self, parent):
            super().__init__(parent)
            self._generation = 0
            self._reply = self._manager = self._timer = None
            self.version = parse_version(diagnostics.VERSION).tag
            self.channel = diagnostics.CHANNEL
            self.setWindowTitle("检查更新")
            self.setFixedWidth(440)
            self.setStyleSheet(card_style(parent.controls.preferences.options.theme))
            layout = QVBoxLayout(self)
            layout.setContentsMargins(22, 20, 22, 20)
            layout.setSpacing(14)
            title = QLabel("Antigravity Pet  " + self.version + (" · 测试版" if self.channel == "beta" else ""))
            title.setObjectName("dialogTitle")
            layout.addWidget(title)
            self.status = QLabel()
            self.status.setTextFormat(Qt.PlainText)
            self.status.setWordWrap(True)
            self.status.setMinimumHeight(46)
            layout.addWidget(self.status)
            note = QLabel("仅检查最近 10 个官方发布，不自动下载或执行。下载后请核对 SHA-256。")
            note.setWordWrap(True)
            note.setObjectName("hintLabel")
            layout.addWidget(note)
            row = QHBoxLayout()
            layout.addLayout(row)
            self.page = QPushButton("打开 GitHub 发布页")
            self.page.setObjectName("ghostButton")
            self.page.setAutoDefault(False)
            self.page.setDefault(False)
            self.page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.result.url)))
            row.addWidget(self.page)
            row.addStretch()
            self.close_button = QPushButton("关闭")
            self.close_button.setAutoDefault(True)
            self.close_button.setDefault(True)
            self.close_button.clicked.connect(self.reject)
            row.addWidget(self.close_button)
            self.check = QPushButton("立即检查")
            self.check.setObjectName("primaryButton")
            self.check.setAutoDefault(False)
            self.check.setDefault(False)
            self.check.clicked.connect(self.start)
            row.addWidget(self.check)
            self.close_button.setFocus()
            QApplication.instance().aboutToQuit.connect(self.stop)
            self.render(Result("initial"))

        def render(self, result):
            self.result = result
            self.status.setText("  ".join(filter(None, (MESSAGES[result.status], result.tag, result.published))))
            self.check.setText("取消检查" if result.status == "checking" else "立即检查")

        def start(self):
            if self._reply is not None:
                self.stop()
                self.render(Result("cancelled"))
                return
            request = QNetworkRequest(QUrl(RELEASES_API_URL))
            for key, value in (("CacheLoadControlAttribute", QNetworkRequest.AlwaysNetwork),
                               ("CacheSaveControlAttribute", False),
                               ("CookieLoadControlAttribute", QNetworkRequest.Manual),
                               ("CookieSaveControlAttribute", QNetworkRequest.Manual),
                               ("AuthenticationReuseAttribute", QNetworkRequest.Manual),
                               ("RedirectPolicyAttribute", QNetworkRequest.ManualRedirectPolicy)):
                request.setAttribute(getattr(QNetworkRequest, key), value)
            request.setRawHeader(b"Accept", b"application/vnd.github+json")
            request.setRawHeader(b"Accept-Encoding", b"identity")
            request.setRawHeader(b"X-GitHub-Api-Version", b"2022-11-28")
            request.setRawHeader(b"User-Agent", ("AntigravityPet/" + self.version).encode("ascii"))
            self._manager = QNetworkAccessManager(self)
            self._manager.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
            self._generation += 1
            generation = self._generation
            self.render(Result("checking"))
            self.data = bytearray()
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setTimerType(Qt.PreciseTimer)
            self._timer.start(REQUEST_TIMEOUT_MS)
            reply = self._reply = self._manager.get(request)
            reply.setReadBufferSize(MAX_RESPONSE_BYTES + 1)

            def receive(event):
                if self._reply is not reply or generation != self._generation:
                    return
                try:
                    if event in ("error", "timeout"):
                        result = Result(event)
                    else:
                        result = self.consume(reply, event)
                        if result is None:
                            return
                except (UpdateCheckError, RuntimeError, OSError):
                    result = Result("error")
                self.stop()
                self.render(result)

            self._timer.timeout.connect(lambda: receive("timeout"))
            reply.sslErrors.connect(lambda errors: receive("error"))
            reply.errorOccurred.connect(lambda code: receive("error"))
            reply.metaDataChanged.connect(lambda: receive("headers"))
            reply.readyRead.connect(lambda: receive("data"))
            reply.finished.connect(lambda: receive("finished"))

        def consume(self, reply, event):
            if (reply.url().toString() != RELEASES_API_URL
                    or reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) != 200
                    or bytes(reply.rawHeader("Content-Encoding")).strip().lower() not in (b"", b"identity")):
                raise UpdateCheckError()
            if event == "headers":
                return
            self.data.extend(reply.read(MAX_RESPONSE_BYTES - len(self.data) + 1))
            if len(self.data) > MAX_RESPONSE_BYTES:
                raise UpdateCheckError()
            if event == "finished":
                if reply.error() != QNetworkReply.NoError or reply.bytesAvailable():
                    raise UpdateCheckError()
                return parse_releases(self.data, self.version, self.channel)

        def stop(self):
            self._generation += 1
            reply, self._reply = self._reply, None
            if self._timer:
                self._timer.stop()
                self._timer.deleteLater()
                self._timer = None
            if reply is not None:
                if not reply.isFinished():
                    reply.abort()
                reply.deleteLater()
            if self._manager:
                self._manager.deleteLater()
                self._manager = None

        def done(self, code):
            self.stop()
            super().done(code)

    globals()[name] = UpdateDialog
    return UpdateDialog

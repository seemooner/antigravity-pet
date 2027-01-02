import json
from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QUrl, Qt, QByteArray
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest as Request, QNetworkReply, QNetworkProxy
from PySide6.QtTest import QTest

from test_placement import PetFixture
import update_check as u
from tools import build_manifest


def row(tag, pre=False):
    return dict(tag_name=tag, draft=False, prerelease=pre, published_at="2027-01-02T00:00:00Z",
                html_url="https://invalid.example", body="PRIVATE", assets=["PRIVATE"])


class Parsing(TestCase):
    def test_no_qt(self):
        subprocess.run([sys.executable, "-B", "-c",
                        "import update_check,sys; assert 'PySide6' not in sys.modules"], check=True)

    def test_versions(self):
        for bad in ("V1.0.0", "v1.0.0/", "1.0.0\n", "１.0.0", "01.2.3", "1.2", "100000.0.0",
                    "1.2.3-beta.01", "1.2.3+build", "../2.7.0", "2.0.0?x", None):
            with self.assertRaises(u.UpdateCheckError):
                u.parse_version(bad)
        tags = ["1.0.0-alpha.2", "1.0.0-beta.1", "1.0.0-rc.1", "1.0.0-rc.12", "v1.0.0", "1.1.0"]
        ranks = [u.parse_version(tag).rank for tag in tags]
        self.assertEqual(ranks, sorted(ranks))

    def test_selection(self):
        def check(*rows, channel="stable"):
            return u.parse_releases(json.dumps(rows).encode(), "2.7.0", channel)
        self.assertEqual(check().status, "no_release")
        self.assertEqual(check(dict(draft=True, prerelease=False)).status, "no_release")
        self.assertEqual(check(row("2.7.0")).status, "up_to_date")
        self.assertEqual(check(row("2.7.0"), channel="beta").status, "update_available")
        beta = row("v3.0.0-beta.2", True)
        self.assertEqual(check(beta).status, "prerelease_available")
        result = check(beta, row("v2.9.0"), row("2.8.0"))
        self.assertEqual(result.url, u.RELEASE_TAG_BASE_URL + "v2.9.0")
        self.assertEqual(result.published, "2027-01-02")
        self.assertNotIn("PRIVATE", str(result))

    def test_malformed(self):
        for bad in (None, "[]", b"\xff", b"{}", b"[{}]", b"["*3000, b"[NaN]", b"[Infinity]",
                    b'[{"draft":true,"draft":true,"prerelease":false}]', b" "*u.MAX_RESPONSE_BYTES+b"[]",
                    *[json.dumps([item]).encode() for item in (
                        row("1.0.0-beta.1"), row("2.7.1", True), row("2.7.0") | dict(draft=0),
                        row("2.7.0") | dict(prerelease=1), row("3.0.0/evil"))]):
            with self.assertRaises(u.UpdateCheckError):
                u.parse_releases(bad, "2.7.0")

    def test_build_channel(self):
        with self.assertRaises(ValueError):
            build_manifest.snapshot(Path("."), "2.7.0", channel="other")


class Reply(QNetworkReply):
    def __init__(self, parent):
        super().__init__(parent)
        self.setUrl(QUrl(u.RELEASES_API_URL))
        self.setAttribute(Request.HttpStatusCodeAttribute, 200)
        self.payload = b""
        self.reads = []
        self.aborted = False

    def read(self, count):
        self.reads.append(count)
        result, self.payload = self.payload[:count], self.payload[count:]
        return QByteArray(result)

    def bytesAvailable(self):
        return len(self.payload)

    def abort(self):
        self.aborted = True
        self.finished.emit()


class DialogTests(PetFixture):
    def setUp(self):
        super().setUp()
        self.get = self.enterContext(patch.object(QNetworkAccessManager, "get"))
        settings = self.pet.controls.settings
        settings.open_current()
        settings.update_check_button.click()
        self.d = settings.findChild(u.UpdateDialog)
        self.addCleanup(self.d.close)
        self.get.assert_not_called()

    def start(self):
        reply = Reply(self.d)
        self.get.return_value = reply
        self.d.check.click()
        return reply

    def test_manual_request_only(self):
        reply = self.start()
        request = self.get.call_args.args[0]
        self.assertEqual(request.url().toString(), u.RELEASES_API_URL)
        self.assertEqual(self.d._manager.proxy().type(), QNetworkProxy.NoProxy)
        self.assertEqual(request.rawHeader("Accept-Encoding"), b"identity")
        self.assertEqual(request.attribute(Request.RedirectPolicyAttribute), Request.ManualRedirectPolicy)
        for key in (Request.CookieLoadControlAttribute, Request.CookieSaveControlAttribute,
                    Request.AuthenticationReuseAttribute):
            self.assertEqual(request.attribute(key), Request.Manual)
        self.assertEqual(reply.readBufferSize(), u.MAX_RESPONSE_BYTES + 1)
        self.assertEqual(self.d._timer.interval(), 10000)
        reply.payload = b"["
        reply.readyRead.emit()
        reply.payload = json.dumps(row("v9.0.0")).encode()+b"]"
        reply.finished.emit()
        self.assertEqual(reply.reads, [u.MAX_RESPONSE_BYTES + 1, u.MAX_RESPONSE_BYTES])
        self.assertEqual(self.d.result.status, "update_available")
        with patch("PySide6.QtGui.QDesktopServices.openUrl") as browser:
            self.d.page.click()
            self.assertEqual(browser.call_args.args[0].toString(), u.RELEASE_TAG_BASE_URL + "v9.0.0")

    def test_http_encoding_url_tls(self):
        for code in (301, 302, 307, 308, 204, 404, 500):
            reply = self.start()
            reply.setAttribute(Request.HttpStatusCodeAttribute, code)
            reply.metaDataChanged.emit()
            self.assertTrue(reply.aborted)
            self.assertEqual(self.d.result.status, "error")
        reply = self.start()
        reply.setRawHeader(b"Content-Encoding", b"gzip")
        reply.metaDataChanged.emit()
        self.assertTrue(reply.aborted)
        reply = self.start()
        reply.setUrl(QUrl("https://example.invalid/PRIVATE"))
        reply.finished.emit()
        self.assertNotIn("PRIVATE", self.d.status.text())
        self.assertEqual(self.d.result.status, "error")
        reply = self.start()
        reply.sslErrors.emit([])
        self.assertTrue(reply.aborted)

    def test_limit_and_tail(self):
        for tail in (False, True):
            reply = self.start()
            reply.payload = b"[]" + b" " * (u.MAX_RESPONSE_BYTES - 2)
            reply.readyRead.emit()
            reply.payload = b"xx"
            (reply.finished if tail else reply.readyRead).emit()
            self.assertEqual(reply.reads[-1], 1)
            self.assertEqual(self.d.result.status, "error")
            self.assertTrue(reply.aborted)

    def test_abort_reentry_timeout_escape(self):
        old = self.start()
        self.d.check.click()
        self.assertTrue(old.aborted)
        self.assertEqual(self.d.result.status, "cancelled")
        current = self.start()
        old.finished.emit()
        self.assertIs(self.d._reply, current)
        self.d._timer.timeout.emit()
        self.assertEqual(self.d.result.status, "timeout")
        self.assertTrue(current.aborted)
        last = self.start()
        QTest.keyClick(self.d, Qt.Key_Escape)
        self.assertTrue(last.aborted)
        self.assertIsNone(self.d._reply)

    def test_enter_on_open_closes_without_network_or_browser(self):
        self.assertTrue(self.d.close_button.isDefault())
        self.assertFalse(self.d.page.autoDefault())
        self.assertFalse(self.d.check.autoDefault())
        for key in (Qt.Key_Return, Qt.Key_Enter):
            dialog = u.UpdateDialog(self.pet.controls.settings)
            dialog.show()
            self.app.processEvents()
            with patch("PySide6.QtGui.QDesktopServices.openUrl") as browser:
                QTest.keyClick(dialog, key)
                self.app.processEvents()
                browser.assert_not_called()
                self.get.assert_not_called()
                self.assertFalse(dialog.isVisible())
            dialog.deleteLater()

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtNetwork import QNetworkProxy, QNetworkReply
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from chat_dialog import ChatDialog, answer
from chat_stream import ChatStream, LIMIT


def packet(text, field="delta"):
    return json.dumps({"choices": [{field: {"content": text}}]}, ensure_ascii=False).encode()


def event(text):
    return b"data: " + packet(text) + b"\r\n\r\n"


class DecoderTests(unittest.TestCase):
    def test_sniff_and_eof(self):
        for prefix in (b": hi", b"id: 3", b"event: message", b"data: " + packet("")):
            stream = ChatStream()
            raw = b"\xef\xbb\xbf  " + prefix + b"\r\n\r\n" + event("你好") + b'data: {"choices":\ndata: [{"message":{"content":"!"}}]}'
            for byte in raw:
                stream.feed(bytes([byte]), "text/event-streaming")
            self.assertEqual(stream.finish(), "你好!")
            self.assertEqual(stream.received, len(raw))

    def test_status_pending_and_limit(self):
        stream = ChatStream()
        stream.feed(event("hello"), pending=True)
        self.assertFalse(stream.text)
        stream.feed(b":" + b"x" * (LIMIT - stream.received - 1), "Text/Event-Stream; charset=utf-8")
        self.assertEqual(stream.text, "hello")
        self.assertFalse(stream.overflow)
        stream.feed(b"\n")
        self.assertTrue(stream.overflow)

    def test_json_prefix_quotes_and_pending_overflow(self):
        stream = ChatStream()
        text = '片段\\"} {'
        for byte in b"\xef\xbb\xbf \n" + packet(text, "message"):
            stream.feed(bytes([byte]))
        self.assertEqual(stream.finish(), text)
        stream = ChatStream()
        stream.feed(packet("x" * 8001, "message"), pending=True)
        stream.feed(b"")
        self.assertTrue(stream.overflow)

    def test_invalid(self):
        for raw in (event(" "), b"data: bad\n\n", b'data: {"error":{}}\n\n', b"data: [DONE]\n\n"):
            with self.assertRaises(ValueError):
                stream = ChatStream()
                stream.feed(raw)
                stream.finish()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        code, media, chunks, hold, length = self.server.plan
        self.send_response(code)
        if media:
            self.send_header("Content-Type", media)
        if length:
            self.send_header("Content-Length", str(length))
        self.end_headers()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
                self.wfile.flush()
                time.sleep(.015)
            if hold:
                self.server.release.wait(4)
        except OSError:
            pass


class LoopbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.requests = []
        cls.server.release = threading.Event()
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.addClassCleanup(cls.server.release.set)

    def setUp(self):
        self.pet = QWidget()
        self.pet.preferences = SimpleNamespace(options=SimpleNamespace(theme="dark"))
        self.pet.record_companion = Mock()
        self.d = ChatDialog(self.pet)
        self.d.network.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.d.url.setText(f"http://127.0.0.1:{self.server.server_port}/v1")
        self.d.model.setText("test")
        self.addCleanup(self.pet.close)
        self.addCleanup(self.d.close)

    def start(self, chunks, media="", code=200, hold=False, length=None):
        self.server.plan = code, media, chunks, hold, length
        self.d.input.setText("draft")
        self.d.send()
        self.assertEqual(self.d.status.text(), "正在思考…")

    def wait(self, predicate):
        end = time.monotonic() + 2.5
        while not predicate() and time.monotonic() < end:
            QTest.qWait(8)
        self.assertTrue(predicate(), self.d.status.text())

    def settled(self, success):
        d = self.d
        self.wait(lambda: d.reply is None)
        self.assertFalse(any(t.isActive() for t in d._timers))
        self.assertIsNone(d._stream)
        self.assertEqual(d.input.text(), "" if success else "draft")
        self.assertEqual(len(d.history), 2 if success else 0)
        self.assertEqual(self.pet.record_companion.call_count, int(success))
        self.assertTrue(self.server.requests[-1]["stream"])

    def test_fragment_done_without_close(self):
        raw = event("猫咪")
        cut = raw.index("猫".encode()) + 1
        self.start([b"\xef", b"\xbb\xbf da", raw[2:cut], raw[cut:], b"data: [DONE]\n\n"], hold=True)
        self.settled(True)
        self.assertEqual(self.d.history[-1]["content"], "猫咪")
        self.assertEqual(set(self.pet.record_companion.call_args.kwargs), {"cue", "track"})

    def test_exact_and_over(self):
        for media in ("Application/JSON; charset=UTF-8", "text/event-stream"):
            for n in (8000, 8001):
                self.d.clear_chat()
                self.pet.record_companion.reset_mock()
                body = event("蓝" * n) if media.startswith("text") else packet("蓝" * n, "message")
                self.start([body], media, hold=n > 8000)
                self.settled(n == 8000)
                if n == 8001:
                    self.assertIn("过长", self.d.status.text())
                else:
                    self.assertEqual(len(self.d.history[-1]["content"]), n)

    def test_oversized_whitespace(self):
        spaces = " " * 8001
        body = packet(spaces, "message")
        with self.assertRaises(ValueError):
            answer(body)
        for media, payload in (("application/json", body), ("text/event-stream", event(spaces))):
            with self.subTest(media=media):
                self.start([payload], media, hold=True)
                self.settled(False)
                self.assertIn("过长", self.d.status.text())

    def test_network_error_precedes_buffered_done(self):
        d = self.d
        d.input.setText("draft")
        reply = d.reply = Mock()
        reply.attribute.return_value = 200
        reply.error.return_value = QNetworkReply.RemoteHostClosedError
        reply.readAll.return_value = event("partial") + b"data: [DONE]\n\n"
        with patch("pet_behavior.chat_reaction") as reaction:
            d.finish(reply, "draft")
            reaction.assert_not_called()
        reply.readAll.assert_not_called()
        reply.abort.assert_called_once()
        self.assertIsNone(d.reply)
        self.assertIn("连接失败", d.status.text())
        self.assertEqual(d.input.text(), "draft")
        self.assertFalse(d.history)
        self.assertFalse(d.transcript.toPlainText())
        self.pet.record_companion.assert_not_called()

    def test_errors_and_raw_limit(self):
        for code, body, length in ((500, event("private"), None), (200, event("partial"), 1000),
                                   (200, b":" + b"x" * LIMIT, None)):
            self.start([body], code=code, length=length, hold=len(body) > LIMIT)
            self.settled(False)
            self.assertFalse(self.d.transcript.toPlainText())
            self.assertNotIn("private", self.d.status.text())

    def test_heartbeat_total_deadline(self):
        self.start([b": ping\n\n"] * 80, hold=True)
        self.assertEqual(self.d.total_timeout.interval(), 120000)
        self.assertEqual(self.d.timeout.interval(), 45000)
        self.d.total_timeout.start(300)
        self.settled(False)
        self.assertIn("总时限", self.d.status.text())

    def test_stop_resend(self):
        self.start([event("partial")], hold=True)
        d = self.d
        self.wait(lambda: "partial" in d.transcript.toPlainText())
        self.assertEqual(d.status.text(), "正在回复…")
        timers, old, generation = d._timers, d.reply, d._generation
        d.stop("停止")
        self.start([packet("second", "message")])
        for timer in timers:
            timer.timeout.emit()
        d.finish(old, "stale", generation)
        self.settled(True)
        self.assertEqual(d.history[-1]["content"], "second")

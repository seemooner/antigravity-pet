"""Explicit, session-only Chat Completions client. No AG credentials or tools."""
import json
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QTextEdit, QVBoxLayout)

from star_card_style import PALETTES, card_style

PROMPT = "你是星耀紫罗兰，一位陪伴用户的猫娘魔法偶像。用用户的语言自然简短地闲聊。不要声称能看到桌面、执行任务或读取额度。"
LIMIT = 1_048_576


def endpoint(text):
    value = text.strip().rstrip("/")
    if any(c.isspace() or c in "\\?#@" for c in value):
        raise ValueError
    parts = urlsplit(value)
    if not parts.hostname or parts.port == 0:
        raise ValueError
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError
    if parts.path.endswith(("/responses", "/messages", "/models")):
        raise ValueError
    return value if value.endswith("/chat/completions") else value + "/chat/completions"


def answer(raw):
    text = json.loads(raw)["choices"][0]["message"]["content"]
    if not isinstance(text, str) or not text.strip():
        raise ValueError
    return text.strip()[:8000]


class ChatDialog(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.setWindowTitle("猫娘闲聊 · 星耀紫罗兰")
        self.resize(470, 530)
        self.network = QNetworkAccessManager(self)
        self.reply = None
        self.history = []
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(lambda: self.stop("等待超时，可重新发送。"))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.url, self.model, self.key = QLineEdit(), QLineEdit(), QLineEdit()
        self.url.setPlaceholderText("https://服务地址/v1")
        self.model.setPlaceholderText("服务商提供的模型名称")
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("仅本次打开有效，本地服务可留空")
        for label, field in (("服务地址", self.url), ("模型", self.model), ("API 密钥", self.key)):
            form.addRow(label, field)
        layout.addLayout(form)
        self.url.textChanged.connect(self.change_service)
        self.model.textChanged.connect(self.clear_chat)
        note = QLabel("使用 Chat Completions。发送时会附带最近 6 轮对话，服务商可能计费。关闭窗口会清空密钥和聊天记录。")
        note.setWordWrap(True)
        note.setObjectName("quotaStatus")
        layout.addWidget(note)
        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setPlaceholderText("今天想聊点什么？")
        layout.addWidget(self.transcript)
        self.status = QLabel("填写服务地址和模型后即可聊天。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.input = QLineEdit()
        self.input.setMaxLength(2000)
        self.input.setPlaceholderText("写一句话，按 Enter 发送")
        self.input.returnPressed.connect(self.send)
        layout.addWidget(self.input)
        row = QHBoxLayout()
        self.clear = QPushButton("清空对话")
        self.cancel = QPushButton("停止")
        self.submit = QPushButton("发送")
        self.submit.setObjectName("quotaRefresh")
        for button, slot in ((self.clear, self.clear_chat), (self.cancel, lambda: self.stop("已停止。")),
                             (self.submit, self.send)):
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)
        self.busy(False)

    def open_current(self):
        theme = self.pet.preferences.options.theme
        _, surface, border, ink, *_ = PALETTES[theme]
        self.setStyleSheet(card_style(theme) + f"""
            QLineEdit, QTextEdit {{ background:{surface}; color:{ink}; padding:7px;
                border:1px solid {border}; border-radius:6px; }}
        """)
        self.show()
        self.raise_()
        self.activateWindow()
        (self.input if self.url.text() and self.model.text() else self.url).setFocus()

    def busy(self, active):
        for widget in (self.url, self.model, self.key, self.input, self.submit, self.clear):
            widget.setEnabled(not active)
        self.cancel.setEnabled(active)

    def change_service(self):
        self.key.clear()
        self.clear_chat()

    def clear_chat(self):
        self.stop("")
        self.history.clear()
        self.transcript.clear()
        self.input.clear()
        self.status.setText("对话已清空。")

    def send(self):
        if self.reply is not None:
            return
        text, model = self.input.text().strip(), self.model.text().strip()
        try:
            url = QUrl(endpoint(self.url.text()), QUrl.StrictMode)
            if not url.isValid() or not url.host():
                raise ValueError
        except ValueError:
            self.status.setText("请填写 HTTPS 服务地址。仅本机可用 HTTP，不支持查询参数。")
            return
        if not text or not model:
            self.status.setText("请填写模型和消息。")
            return
        key = self.key.text().strip()
        if key and (not key.isascii() or not key.isprintable()):
            self.status.setText("请检查密钥格式。")
            return
        request = QNetworkRequest(url)
        request.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        if key:
            request.setRawHeader(b"Authorization", b"Bearer " + key.encode("ascii"))
        messages = [{"role": "system", "content": PROMPT}, *self.history[-12:],
                    {"role": "user", "content": text}]
        payload = json.dumps(dict(model=model, messages=messages, stream=False)).encode()
        self.busy(True)
        self.status.setText("正在等待回复…")
        reply = self.reply = self.network.post(request, payload)
        reply.setReadBufferSize(LIMIT+1)
        reply.readyRead.connect(lambda: self.check_size(reply))
        reply.finished.connect(lambda: self.finish(reply, text))
        self.timeout.start(45000)

    def check_size(self, reply):
        if self.reply is reply and reply.bytesAvailable() > LIMIT:
            self.stop("回复过长，已停止接收。")

    def stop(self, reason):
        reply, self.reply = self.reply, None
        self.timeout.stop()
        if reply is not None:
            reply.abort()
            reply.deleteLater()
            self.busy(False)
            self.status.setText(reason)

    def finish(self, reply, text):
        if self.reply is not reply:
            return
        self.reply = None
        self.timeout.stop()
        self.busy(False)
        self.input.setFocus()
        code = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        reply.deleteLater()
        if code != 200 or reply.error() != QNetworkReply.NoError or reply.bytesAvailable() > LIMIT:
            self.status.setText(f"请求失败（HTTP {code}），请检查服务配置。" if code else "连接失败，请检查网络和服务地址。")
            return
        try:
            response = answer(bytes(reply.readAll()))
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            self.status.setText("没有收到有效文字回复，请检查服务协议。")
            return
        self.history.extend([dict(role="user", content=text), dict(role="assistant", content=response)])
        self.history = self.history[-12:]
        self.transcript.setPlainText("\n\n".join(("你　" if m["role"] == "user" else "紫罗兰　") +
                                                m["content"] for m in self.history))
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.input.clear()
        self.status.setText("已回复。")
        if self.pet.isVisible() and not self.pet.dock and self.pet.gesture is None:
            self.pet.start_interaction("happy")

    def hideEvent(self, event):
        self.key.clear()
        self.clear_chat()
        super().hideEvent(event)

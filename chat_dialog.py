"""Explicit, session-only Chat Completions client. No AG credentials or tools."""
import html
import json

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QPushButton, QTextEdit, QVBoxLayout,
)

from chat_stream import ChatStream, LIMIT, parse_json_answer
from chat_presets import ChatPreset, endpoint, service_id, service_url, upsert
from star_card_style import PALETTES, TOKENS, StyledComboBox, card_style

PROMPT = "你是 Gemini，一位陪伴用户的猫娘桌面伙伴。用用户的语言自然简短地闲聊。不要声称能看到桌面、执行任务或读取额度。"


def answer(raw):
    text, _ = parse_json_answer(raw)
    if not text:
        raise ValueError
    return text


class ChatDialog(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self._theme = pet.preferences.options.theme if pet.preferences else "dark"
        self.setWindowTitle("猫娘闲聊 · Gemini")
        self.resize(480, 580)
        self.network = QNetworkAccessManager(self)
        self.reply = None
        self.history = []
        self._status_warn = False
        self._generation = 0
        self._stream = None
        self._timers = ()
        self._init_timers()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Gemini")
        title.setObjectName("dialogTitle")
        subtitle = QLabel("临时对话 · 关闭后清空")
        subtitle.setObjectName("dialogSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)
        self.conn_toggle = QPushButton()
        self.conn_toggle.setObjectName("collapseToggle")
        self.conn_toggle.setAutoDefault(False)
        self.conn_toggle.clicked.connect(
            lambda: self.set_connection_expanded(not self.conn_panel.isVisible())
        )
        header.addWidget(self.conn_toggle)
        layout.addLayout(header)

        self.conn_panel = QFrame()
        self.conn_panel.setObjectName("infoCard")
        conn_layout = QVBoxLayout(self.conn_panel)
        conn_layout.setContentsMargins(14, 12, 14, 12)
        conn_layout.setSpacing(8)
        self._name_dialog = None
        self._name_generation = 0
        self.preset_box = None
        if hasattr(pet.preferences, "chat_presets") and callable(getattr(pet.preferences, "save_chat_presets", None)):
            self._build_presets(conn_layout)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        self.url, self.model, self.key = QLineEdit(), QLineEdit(), QLineEdit()
        self.url.setPlaceholderText("https://服务地址/v1")
        self.model.setPlaceholderText("服务商提供的模型名称")
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("仅本次窗口有效，本地服务可留空")
        for label_text, field in (("服务地址", self.url), ("模型", self.model), ("临时密钥", self.key)):
            lbl = QLabel(label_text)
            lbl.setObjectName("formLabel")
            field.setAccessibleName(label_text)
            form.addRow(lbl, field)
        conn_layout.addLayout(form)
        conn_hint = QLabel("更换服务地址会清空密钥和对话，切换模型会清空对话")
        conn_hint.setObjectName("hintLabel")
        conn_hint.setWordWrap(True)
        conn_layout.addWidget(conn_hint)
        layout.addWidget(self.conn_panel)

        self.url.textChanged.connect(self.change_service)
        self.model.textChanged.connect(self._on_model_changed)

        note = QLabel("发送时会附带最近 6 轮对话，服务商可能计费")
        note.setWordWrap(True)
        note.setObjectName("hintLabel")
        layout.addWidget(note)

        self.transcript = QTextEdit()
        self.transcript.setObjectName("chatTranscript")
        self.transcript.setReadOnly(True)
        self.transcript.setMinimumHeight(120)
        self.transcript.document().setDocumentMargin(6)
        self.transcript.setPlaceholderText("今天想聊点什么？")
        self.transcript.setAccessibleName("对话记录")
        layout.addWidget(self.transcript, 1)

        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status = QLabel("填写服务地址和模型后即可聊天")
        self.status.setObjectName("quotaStatus")
        self.status.setWordWrap(True)
        self.retry = QPushButton("重试")
        self.retry.setObjectName("retryButton")
        self.retry.setAutoDefault(False)
        self.retry.clicked.connect(self.send)
        self.retry.hide()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.retry)
        layout.addLayout(status_row)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self.input = QLineEdit()
        self.input.setMaxLength(2000)
        self.input.setPlaceholderText("说一句话，按 Enter 发送")
        self.input.setAccessibleName("聊天输入框")
        self.input.returnPressed.connect(self.send)
        self.submit = QPushButton("发送")
        self.submit.setObjectName("primaryButton")
        self.cancel = QPushButton("停止")
        self.cancel.setObjectName("stopButton")
        for button, slot in ((self.submit, self.send), (self.cancel, lambda: self.stop("已停止。"))):
            button.setAutoDefault(False)
            button.clicked.connect(slot)
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.submit)
        input_row.addWidget(self.cancel)
        layout.addLayout(input_row)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.clear = QPushButton("清空对话")
        self.clear.setObjectName("textLink")
        self.clear.setAutoDefault(False)
        self.clear.clicked.connect(self.clear_chat)
        privacy = QLabel("密钥仅在本次窗口有效")
        privacy.setObjectName("hintLabel")
        footer.addWidget(self.clear)
        footer.addStretch(1)
        footer.addWidget(privacy)
        layout.addLayout(footer)

        self.set_connection_expanded(True)
        self.busy(False)
        self.setStyleSheet(card_style(self._theme))
        if self.preset_box is not None:
            self._fit_presets()

    def _build_presets(self, layout):
        row = QHBoxLayout()
        self.preset_box = StyledComboBox()
        self.preset_box.set_theme(self._theme)
        self.preset_box.setAccessibleName("服务预设")
        self.preset_box.setPlaceholderText("选择预设")
        self.preset_box.setSizeAdjustPolicy(StyledComboBox.AdjustToContents)
        self.preset_box.currentIndexChanged.connect(self._switch_preset)
        row.addWidget(self.preset_box, 1)
        self.save_preset = QPushButton("保存")
        self.delete_preset = QPushButton("删除")
        for button, slot in ((self.save_preset, self._name_preset), (self.delete_preset, self._delete_preset)):
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)
        hint = QLabel("预设仅保存名称、服务地址和模型（明文），不保存密钥")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._refresh_presets(-1)

    def _refresh_presets(self, index):
        with QSignalBlocker(self.preset_box):
            self.preset_box.clear()
            self.preset_box.addItems([item.name for item in self.pet.preferences.chat_presets])
            self.preset_box.setCurrentIndex(index)
        self.delete_preset.setEnabled(index >= 0)
        self._fit_presets()

    def _fit_presets(self):
        box = self.preset_box
        metrics = box.fontMetrics()
        width = max((metrics.horizontalAdvance(box.itemText(i)) for i in range(box.count())), default=0)
        box.setMinimumWidth(width + 56)

    def _switch_preset(self, index):
        if index < 0:
            return
        item = self.pet.preferences.chat_presets[index]
        try:
            previous = service_id(self.url.text())
        except ValueError:
            previous = None
        model = self.model.text().strip()
        with QSignalBlocker(self.url), QSignalBlocker(self.model), QSignalBlocker(self.preset_box):
            self.url.setText(item.url)
            self.model.setText(item.model)
            self.preset_box.setCurrentIndex(index)
        self.delete_preset.setEnabled(True)
        if previous != service_id(item.url):
            self.key.clear()
            self.clear_chat()
        elif model != item.model:
            self.clear_chat()
        self._update_conn_toggle_text(self.conn_panel.isVisible())

    def _deselect_preset(self):
        if self.preset_box is not None:
            with QSignalBlocker(self.preset_box):
                self.preset_box.setCurrentIndex(-1)
            self.delete_preset.setEnabled(False)

    def _persist_presets(self, items, index, status):
        if not self.pet.preferences.save_chat_presets(items):
            self._set_status("预设写入失败，请重试", warn=True)
            return
        self._refresh_presets(index)
        self._set_status(status)

    def _delete_preset(self):
        items = self.pet.preferences.chat_presets
        index = self.preset_box.currentIndex()
        if index >= 0:
            self._persist_presets(items[:index] + items[index + 1:], -1, "已删除预设")

    def _name_preset(self):
        if self._name_dialog is not None:
            return
        url, model = self.url.text(), self.model.text()
        generation = self._name_generation
        dialog = self._name_dialog = QInputDialog(self)
        dialog.setWindowTitle("保存预设")
        dialog.setLabelText("预设名称（1–32 字，同名覆盖）")
        dialog.setTextValue(self.preset_box.currentText())
        dialog.setOkButtonText("保存")
        dialog.setCancelButtonText("取消")
        dialog.setStyleSheet(card_style(self._theme))

        def complete(result):
            if generation != self._name_generation or dialog is not self._name_dialog:
                return
            self._name_dialog = None
            dialog.deleteLater()
            if result != QDialog.Accepted or (url, model) != (self.url.text(), self.model.text()):
                return
            name = dialog.textValue()
            key = self.key.text().strip()
            if key and any(key in value for value in (name, url, model)):
                self._set_status("预设中不能包含临时密钥", warn=True)
                return
            try:
                items, index = upsert(self.pet.preferences.chat_presets, ChatPreset(name, url, model))
            except ValueError:
                self._set_status("请检查名称、地址和模型，最多 12 条预设，合计不超过 8 KiB", warn=True)
                return
            self._persist_presets(items, index, "已保存预设")

        dialog.finished.connect(complete)
        dialog.open()

    def is_configured(self):
        return bool(self.url.text().strip() and self.model.text().strip())

    def _sync_submit_style(self):
        target = "primaryButton" if self.is_configured() else "quietPrimary"
        if self.submit.objectName() != target:
            self.submit.setObjectName(target)
            style = self.submit.style()
            style.unpolish(self.submit)
            style.polish(self.submit)
            self.submit.update()

    def _set_status(self, text, *, warn=False):
        self._status_warn = warn
        self.status.setText(text)
        tok = TOKENS[self._theme]
        color = tok["warn_fg"] if warn else PALETTES[self._theme][4]
        self.status.setStyleSheet(f"color: {color};")

    def _update_conn_toggle_text(self, expanded):
        state = "已配置" if self.is_configured() else "未配置"
        action = "收起" if expanded else "展开"
        self.conn_toggle.setText(f"{action}连接设置 · {state}")
        self._sync_submit_style()

    def set_connection_expanded(self, expanded):
        expanded = bool(expanded)
        self.conn_panel.setVisible(expanded)
        self._update_conn_toggle_text(expanded)

    def _on_model_changed(self):
        self._deselect_preset()
        self.clear_chat()
        self._update_conn_toggle_text(self.conn_panel.isVisible())

    def render_transcript(self):
        messages = self.history
        if self._stream and self._stream.text:
            messages = [*messages, dict(role="user", content=self.input.text().strip()),
                        dict(role="assistant", content=self._stream.text)]
        if not messages:
            self.transcript.clear()
            return
        _, _, _, ink, muted, violet, *_ = PALETTES[self._theme]
        blocks = []
        for msg in messages:
            safe = html.escape(msg["content"]).replace("\n", "<br>")
            mine = msg["role"] == "user"
            align, speaker, accent = ("right", "我", muted) if mine else ("left", "Gemini", violet)
            blocks.append(
                f'<p align="{align}" style="margin:0 0 4px; color:{accent}; font-size:12px; '
                f'font-weight:600;">{speaker}</p>'
                f'<p align="{align}" style="margin:0 0 16px; color:{ink}; font-size:14px;">{safe}</p>'
            )
        self.transcript.setHtml("".join(blocks))
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum())

    def apply_theme(self, theme):
        self._theme = theme
        self.setStyleSheet(card_style(theme))
        if self.preset_box is not None:
            self.preset_box.set_theme(theme)
            self._fit_presets()
        if self._name_dialog is not None:
            self._name_dialog.setStyleSheet(card_style(theme))
        self.render_transcript()
        self._set_status(self.status.text(), warn=self._status_warn)

    def open_current(self):
        self.apply_theme(self.pet.preferences.options.theme)
        configured = self.is_configured()
        self.set_connection_expanded(not configured)
        self.show()
        self.raise_()
        self.activateWindow()
        (self.input if configured else self.url).setFocus()

    def busy(self, active):
        if self.preset_box is not None:
            self.preset_box.setEnabled(not active)
            self.save_preset.setEnabled(not active)
            self.delete_preset.setEnabled(not active and self.preset_box.currentIndex() >= 0)
        for widget in (self.url, self.model, self.key, self.input, self.clear):
            widget.setEnabled(not active)
        self.submit.setEnabled(not active)
        self.submit.setVisible(not active)
        self.cancel.setEnabled(active)
        self.cancel.setVisible(active)
        if active:
            self.retry.hide()

    def change_service(self):
        self._deselect_preset()
        self.key.clear()
        self.clear_chat()
        self._update_conn_toggle_text(self.conn_panel.isVisible())

    def clear_chat(self):
        self.stop("")
        self.history.clear()
        self.transcript.clear()
        self.input.clear()
        self.retry.hide()
        self._set_status("对话已清空")

    def send(self):
        if self.reply is not None:
            return
        text, model = self.input.text().strip(), self.model.text().strip()
        try:
            url = service_url(self.url.text())
        except ValueError:
            self.set_connection_expanded(True)
            self._set_status("请填写 HTTPS 服务地址。仅本机可用 HTTP，不支持查询参数。")
            return
        if not text or not model:
            if not model:
                self.set_connection_expanded(True)
            self._set_status("请填写模型和消息。")
            return
        key = self.key.text().strip()
        if key and (not key.isascii() or not key.isprintable()):
            self.set_connection_expanded(True)
            self._set_status("请检查密钥格式。")
            return
        request = QNetworkRequest(url)
        request.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        if key:
            request.setRawHeader(b"Authorization", b"Bearer " + key.encode("ascii"))
        messages = [
            {"role": "system", "content": PROMPT},
            *self.history[-12:],
            {"role": "user", "content": text},
        ]
        payload = json.dumps(dict(model=model, messages=messages, stream=True)).encode()
        self.retry.hide()
        self.busy(True)
        self._set_status("正在思考…")
        self._generation += 1
        generation = self._generation
        self._stream = ChatStream()
        self._init_timers()
        self.total_timeout.start()
        self.timeout.start()
        reply = self.reply = self.network.post(request, payload)
        reply.setReadBufferSize(LIMIT + 1)
        reply.readyRead.connect(lambda: self.check_size(reply, generation))
        reply.finished.connect(lambda: self.finish(reply, text, generation))

    def _init_timers(self):
        for timer in self._timers:
            timer.deleteLater()
        generation = self._generation

        def timer_for(interval, callback):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setTimerType(Qt.PreciseTimer)
            timer.setInterval(interval)
            timer.timeout.connect(lambda: generation == self._generation and callback())
            return timer

        self.timeout = timer_for(45000, lambda: self.stop("等待超时，可重新发送"))
        self.total_timeout = timer_for(120000, lambda: self.stop("回复总时限已到，可重新发送"))
        self._render_timer = timer_for(40, self.render_transcript)
        self._timers = self.timeout, self.total_timeout, self._render_timer

    def _detach(self, abort):
        reply, self.reply = self.reply, None
        self._generation += 1
        for timer in self._timers:
            timer.stop()
        self._stream = None
        if abort and hasattr(reply, "abort"):
            reply.abort()
        reply.deleteLater()
        self.busy(False)

    def stop(self, reason):
        if self.reply is None:
            return
        self._detach(True)
        self.render_transcript()
        show_retry = bool(reason and self.input.text().strip())
        self.retry.setVisible(show_retry)
        self._set_status(reason, warn=show_retry)

    def check_size(self, reply, generation=None):
        self._consume(reply, self.input.text().strip(),
                      self._generation if generation is None else generation)

    def finish(self, reply, text, generation=None):
        self._consume(reply, text, self._generation if generation is None else generation, final=True)

    def _consume(self, reply, text, generation, final=False):
        if self.reply is not reply or generation != self._generation or reply is None:
            return
        code = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        if code not in (None, 200):
            self.stop(f"请求失败（HTTP {code}），请检查服务配置")
            return
        if reply.error() != QNetworkReply.NoError or (final and code is None):
            self.stop("连接失败，请检查网络和服务地址")
            return
        if self._stream is None:
            self._stream = ChatStream()
        stream = self._stream
        chunk = bytes(reply.readAll())
        if chunk:
            self.timeout.start()
        media = reply.header(QNetworkRequest.ContentTypeHeader) if hasattr(reply, "header") else ""
        before = len(stream.text)
        try:
            stream.feed(chunk, media or "", pending=code is None)
            if not stream.overflow and not final and not stream.done:
                if len(stream.text) > before:
                    if not before:
                        self._set_status("正在回复…")
                    if not self._render_timer.isActive():
                        self._render_timer.start()
                return
            response = stream.finish()
        except (ValueError, RecursionError):
            self.stop("没有收到有效文字回复，请检查服务协议")
            return
        if stream.overflow:
            self.stop("回复过长，已停止接收。")
            return
        self._detach(not final)
        self.input.setFocus()
        self.history.extend([dict(role="user", content=text), dict(role="assistant", content=response)])
        self.history = self.history[-12:]
        self.render_transcript()
        self.input.clear()
        self.retry.hide()
        self.set_connection_expanded(False)
        self._set_status("已回复")
        from pet_behavior import chat_reaction
        cue, track = chat_reaction(text, getattr(getattr(self.pet, "pack", None), "tracks", ()))
        if hasattr(self.pet, "record_companion"):
            self.pet.record_companion("chat", cue=cue, track=track)
        if self.pet.isVisible() and not self.pet.dock and self.pet.gesture is None:
            self.pet.start_chat_reaction(track)

    def _forget_session(self):
        self._name_generation += 1
        dialog, self._name_dialog = self._name_dialog, None
        if dialog is not None:
            dialog.reject()
            dialog.deleteLater()
        self.key.clear()
        self.clear_chat()

    def done(self, result):
        self._forget_session()
        super().done(result)

    def closeEvent(self, event):
        self._forget_session()
        super().closeEvent(event)

    def hideEvent(self, event):
        if not (event.spontaneous() and self.isMinimized()):
            self._forget_session()
        super().hideEvent(event)

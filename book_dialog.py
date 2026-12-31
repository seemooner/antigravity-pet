from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QLineEdit, QListWidget)
from memory_book import FLAGS, KINDS, LIKES
from star_card_style import PALETTES, StyledCheckBox, StyledComboBox, card_style


class BookConfirmDialog(QDialog):
    def __init__(self, parent, title, message):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(card_style(parent.theme))
        box = QVBoxLayout(self)
        box.addWidget(QLabel(message))
        actions = QHBoxLayout()
        self.cancel_btn = QPushButton("取消")
        self.confirm_btn = QPushButton("确认")
        self.confirm_btn.setAutoDefault(False)
        self.cancel_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn.clicked.connect(self.accept)
        actions.addStretch()
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.confirm_btn)
        box.addLayout(actions)
        self.cancel_btn.setFocus()


class BookDialog(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.book = pet.book
        self.setWindowTitle("记忆与日记")
        self._confirm = None
        self.resize(465, 555)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 18)
        box.setSpacing(10)
        title = QLabel("陪伴手记")
        title.setObjectName("dialogTitle")
        box.addWidget(title)
        hint = QLabel("仅存本机，不记录对话原文。关闭并保存将清除对应记录。")
        hint.setWordWrap(True)
        hint.setObjectName("dialogSubtitle")
        box.addWidget(hint)
        self.checks = {}
        for key, label in zip(FLAGS, ("记住偏好动作与特别日子", "半小时内重开时延续桌宠心情",
                                      "记录每日互动次数，保留最近 30 个活跃日", "主动邀我互动，至少间隔 90 分钟")):
            check = StyledCheckBox(label)
            self.checks[key] = check
            box.addWidget(check)
            if key == "remember":
                line = QHBoxLayout()
                line.setContentsMargins(31, 0, 0, 0)
                self.favorite = StyledComboBox()
                for track, text in LIKES.items():
                    self.favorite.addItem(text, track)
                self.day = QLineEdit()
                self.day.setPlaceholderText("纪念日，例如 08-16")
                self.day.setMaxLength(5)
                for field, name in ((self.favorite, "偏好动作"), (self.day, "纪念日（月-日）")):
                    field.setAccessibleName(name)
                    field.setEnabled(check.isChecked())
                    check.toggled.connect(field.setEnabled)
                    line.addWidget(field)
                box.addLayout(line)
        heading = QLabel("陪伴日记")
        heading.setObjectName("cardTitle")
        box.addWidget(heading)
        self.rows = QListWidget()
        self.rows.setAccessibleName("每日互动摘要")
        self.rows.setWordWrap(True)
        self.rows.setSelectionMode(QListWidget.NoSelection)
        box.addWidget(self.rows)
        self.notice = QLabel()
        self.notice.setObjectName("smallPrint")
        self.notice.setWordWrap(True)
        box.addWidget(self.notice)
        actions = QHBoxLayout()
        for label, callback in (("清空本页", self.clear_book), ("取消", self.reject), ("保存", self.commit)):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.setObjectName("primaryButton" if callback == self.commit else "ghostButton")
            if callback == self.reject:
                actions.addStretch(1)
            if callback == self.commit:
                self.save_btn = button
            button.clicked.connect(callback)
            actions.addWidget(button)
        box.addLayout(actions)

        self.apply_theme(pet.preferences.options.theme)
        self.reload()

    def apply_theme(self, theme):
        self.theme = theme
        _, surface, edge, ink, muted, _, _, _ = PALETTES[theme]
        self.setStyleSheet(card_style(theme) + f"""
            QListWidget {{ background:{surface}; color:{ink}; border:1px solid {edge};
                           border-radius:10px; padding:6px; }}
            QListWidget::item {{ padding:8px 6px; }}
            QLabel#smallPrint {{ color:{muted}; }}
        """)
        for check in self.checks.values():
            check.set_theme(theme)
        self.favorite.set_theme(theme)
        if self._confirm:
            self._confirm.setStyleSheet(card_style(theme))

    def open_current(self):
        self.apply_theme(self.pet.preferences.options.theme)
        if not self.isVisible():
            self.reload()
            self.show()
        target = self._confirm or self
        target.raise_()
        target.activateWindow()
        if not target.focusWidget():
            target.setFocus()

    def reload(self):
        self._loaded_revision = self.book.revision
        for key, check in self.checks.items():
            check.setChecked(self.book.data[key])
        self.favorite.setCurrentIndex(self.favorite.findData(self.book.data["favorite"]))
        self.day.setText(self.book.data["day"])
        self.notice.setText(self.book.error or "主动邀请遵守作息与关怀的免打扰设置。")
        self.save_btn.setEnabled(not self.book.read_failed)
        self.save_btn.setToolTip(self.book.error if self.book.read_failed else "")
        self.refresh()

    def refresh(self):
        self.rows.clear()
        days = self.book.data["days"]
        for day in sorted(days, reverse=True):
            row = days[day]
            self.rows.addItem(day + "   " + "  ".join(f"{KINDS[k]} {v}" for k,v in row.items()))
        if not days:
            self.rows.addItem("暂无记录。开启日记后，下一次互动会记在这里。")

    def _ask(self, title, message, callback):
        if self._confirm:
            return
        dialog = self._confirm = BookConfirmDialog(self, title, message)

        def finish(result):
            dialog.deleteLater()
            if dialog is self._confirm:
                self._confirm = None
                if result == QDialog.Accepted and self._current():
                    callback()

        dialog.finished.connect(finish)
        dialog.open()

    def done(self, result):
        dialog, self._confirm = self._confirm, None
        if dialog:
            dialog.reject()
        super().done(result)

    def _current(self):
        if self._loaded_revision == self.book.revision:
            return True
        self.reload()
        self.notice.setText("记录已更新，请重新确认后再保存")
        return False

    def clear_book(self):
        self._ask("清空本页", "清空偏好、心情和日记并关闭本页开关？此操作无法恢复。", self._clear)

    def _clear(self):
        if self.book.clear():
            self.pet.controls.care.configure()
            self.pet.dismiss_reaction()
            self.accept()
        else:
            self.notice.setText(self.book.error)

    def commit(self):
        if self._confirm or not self._current():
            return
        if self.book.read_failed:
            self.notice.setText(self.book.error)
            return
        flags = {key: check.isChecked() for key,check in self.checks.items()}
        if any(self.book.data[k] and not flags[k] for k in FLAGS[:3]):
            self._ask("关闭记录", "同时清除关闭项目的本地记录？", lambda: self._save(flags))
            return
        self._save(flags)

    def _save(self, flags):
        try:
            saved = self.book.configure(flags, self.favorite.currentData(), self.day.text().strip())
        except ValueError:
            self.notice.setText("请输入有效的月日，例如 08-16，也可以留空。")
            return
        if saved:
            self.pet.controls.care.configure()
            self.accept()
        else:
            self.notice.setText(self.book.error)

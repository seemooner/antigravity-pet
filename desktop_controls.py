"""Independent Windows tray and desktop settings surfaces."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import subprocess

from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QSystemTrayIcon,
    QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from action_state import Action
from fullscreen_yield import FullscreenYieldController, is_pet_monitor_fullscreen
from focus_session import FocusSession
from care import Care
from legacy_history_import import import_bailong_history, preview_bailong_history
import login_start
import placement
import quick_actions
import profile_backup as backup
import global_hotkeys as hotkeys
from pet_preferences import ACTIVITY_LEVELS, PET_SIZES, REFRESH_MINUTES
from preferences_import import adapt_legacy_settings, preview_preferences
from quota_history import read_history
from star_card_style import StyledCheckBox, StyledComboBox, card_style, menu_style, style_menu, tray_icon


IMPORT_LABELS = {
    "theme": "星盘配色", "always_on_top": "角色置顶", "random_peek": "随机探头",
    "refresh_minutes": "额度刷新", "quota_group": "额度组",
}
FALLBACK = {"missing": "旧设置未提供", "invalid": "旧值无效", "unavailable": "额度组不可用"}


def _divider():
    line = QFrame()
    line.setObjectName("divider")
    line.setFrameShape(QFrame.HLine)
    return line


def _hint(text=""):
    label = QLabel(text)
    label.setObjectName("hintLabel")
    label.setWordWrap(True)
    return label


def _form_label(text):
    label = QLabel(text)
    label.setObjectName("formLabel")
    return label


def _scroll(page):
    area = QScrollArea()
    area.setFrameShape(QFrame.NoFrame)
    area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
    area.setWidgetResizable(True)
    area.setWidget(page)
    page.setAutoFillBackground(False)
    return area


class HotkeyEdit(QPushButton):
    def __init__(self, dialog, name):
        super().__init__()
        self.dialog = dialog
        self.setObjectName("hotkeyEdit")
        self.setProperty("recording", False)
        self.setAccessibleName("录制" + hotkeys.LABELS[name])
        self.setAutoDefault(False)
        self.combo = ""
        self.clicked.connect(self.begin)

    def begin(self):
        self.setFocus()
        self.dialog.set_recorder(self)
        self.setText("请按组合键，Esc 退出")

    def set_combo(self, combo):
        self.combo = combo
        self.setText(combo or "未设置")

    def focusOutEvent(self, event):
        if self.dialog.recorder is self:
            self.dialog.set_recorder(None)
        super().focusOutEvent(event)

    def event(self, event):
        if (event.type() == QEvent.ShortcutOverride and self.dialog.recorder is self
                and event.key() not in (Qt.Key_Tab, Qt.Key_Backtab)):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Tab, Qt.Key_Backtab):
            return super().keyPressEvent(event)
        if self.dialog.recorder is not self:
            if key in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space):
                if not event.isAutoRepeat():
                    self.begin()
                return
            return super().keyPressEvent(event)
        event.accept()
        if event.isAutoRepeat() or key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt):
            return
        if key == Qt.Key_Escape:
            self.dialog.set_recorder(None)
            return
        mods = event.modifiers()
        names = [name for flag, name in ((Qt.ControlModifier, "Ctrl"), (Qt.AltModifier, "Alt"),
                                        (Qt.ShiftModifier, "Shift")) if mods & flag]
        main = "Space" if key == Qt.Key_Space else ""
        if Qt.Key_F1 <= key <= Qt.Key_F11:
            main = f"F{key - Qt.Key_F1 + 1}"
        elif Qt.Key_A <= key <= Qt.Key_Z or Qt.Key_0 <= key <= Qt.Key_9:
            main = chr(key)
        if (not main or len(names) < 2
                or mods & ~(Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier)):
            self.setText("请按两个以上修饰键 + 主键")
            return
        self.set_combo("+".join(names + [main]))
        self.dialog.set_recorder(None)


class SettingsDialog(QDialog):
    def __init__(self, controls):
        super().__init__(controls.pet)
        self.controls = controls
        self._restoring_backup = False
        self._migration_generation = 0
        self.installed = None
        self.setWindowTitle("桌宠设置")
        self.setMinimumWidth(440)

        self.pet_size = StyledComboBox()
        self.pet_size.setAccessibleName("角色尺寸")
        for size, label in zip(PET_SIZES, ("标准 (256px)", "大尺寸 (320px)")):
            self.pet_size.addItem(label, size)

        self.activity = StyledComboBox()
        self.activity.setAccessibleName("待机活跃度")
        for level, label in zip(ACTIVITY_LEVELS, ("安静", "标准", "活泼")):
            self.activity.addItem(label, level)

        self.theme = StyledComboBox()
        self.theme.setAccessibleName("星盘配色")
        self.theme.addItem("夜紫", "dark")
        self.theme.addItem("浅薰衣草", "light")

        self.double_click = StyledComboBox()
        self.middle_click = StyledComboBox()
        for combo, label in ((self.double_click, "双击桌宠"), (self.middle_click, "中键点击")):
            combo.setAccessibleName(label)
            for action, text in quick_actions.MOUSE_ACTIONS.items():
                combo.addItem(text, action)

        self.top = StyledCheckBox("角色保持置顶")
        self.follow_cursor = StyledCheckBox("视线跟随附近的鼠标")
        self.peek = StyledCheckBox("贴边时随机探头")
        self.fullscreen_yield = StyledCheckBox("全屏应用时自动让位")

        self.refresh = StyledComboBox()
        self.refresh.setAccessibleName("额度自动刷新")
        for minutes in REFRESH_MINUTES:
            self.refresh.addItem(f"每 {minutes} 分钟" if minutes else "仅手动", minutes)

        self.autostart = StyledCheckBox("登录 Windows 后自动启动")
        self.autostart_hint = _hint()
        self.hidden = StyledCheckBox("启动时隐藏角色到托盘")

        self.recorder = None
        self.enable_keys = StyledCheckBox("启用全局热键")
        self.edits = {name: HotkeyEdit(self, name) for name in hotkeys.LABELS}
        self.key_status = _hint()
        self.retry_keys = QPushButton("重试注册")
        self.retry_keys.setAutoDefault(False)
        self.retry_keys.clicked.connect(self.retry_hotkeys)
        self._themed_controls = (
            self.enable_keys,
            self.double_click, self.middle_click, self.pet_size, self.activity, self.theme, self.refresh,
            self.top, self.peek, self.follow_cursor, self.fullscreen_yield, self.autostart, self.hidden,
        )

        self.error = QLabel()
        self.error.setObjectName("errorBanner")
        self.error.setWordWrap(True)
        self.error.hide()

        self.import_button = QPushButton("选择设置文件并预览")
        self.import_button.clicked.connect(self.choose_import)
        self.history_import_button = QPushButton("选择历史数据库并预览")
        self.history_import_button.setEnabled(controls.pet.quota_client is not None)
        self.history_import_button.clicked.connect(self.choose_history_import)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        self.tabs.addTab(_scroll(self._build_appearance_tab()), "外观与行为")
        self.tabs.addTab(_scroll(self._build_system_tab()), "系统")
        self.tabs.addTab(_scroll(self._build_migration_tab()), "数据迁移")

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        # Keep standard Save/Cancel roles for compatibility while matching Quota card [ghost][primary] bottom-right.
        buttons.setLayoutDirection(Qt.RightToLeft)
        buttons.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        save_btn = buttons.button(QDialogButtonBox.Save)
        save_btn.setText("保存设置")
        save_btn.setObjectName("primaryButton")
        save_btn.setLayoutDirection(Qt.LeftToRight)
        save_btn.setDefault(True)
        cancel_btn = buttons.button(QDialogButtonBox.Cancel)
        cancel_btn.setText("取消")
        cancel_btn.setObjectName("ghostButton")
        cancel_btn.setLayoutDirection(Qt.LeftToRight)
        buttons.accepted.connect(self.commit)
        buttons.rejected.connect(self.reject)

        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(buttons)

        header = QVBoxLayout()
        header.setSpacing(4)
        title = QLabel("桌宠设置")
        title.setObjectName("dialogTitle")
        descriptions = (
            "调整角色大小、配色和桌面互动方式",
            "管理额度刷新、登录启动与全局热键",
            "备份与恢复本机数据、导入旧记录或查看诊断摘要",
        )
        subtitle = QLabel(descriptions[0])
        self.tabs.currentChanged.connect(lambda index: subtitle.setText(descriptions[index]))
        subtitle.setObjectName("dialogSubtitle")
        header.addWidget(title)
        header.addWidget(subtitle)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addWidget(self.tabs, 1)
        self.errors = _scroll(self.error)
        self.errors.setMaximumHeight(74)
        self.errors.hide()
        layout.addWidget(self.errors)
        layout.addLayout(footer)
        self.resize(520, min(670, self.screen().availableGeometry().height() - 64))

        if controls.preferences:
            self.set_theme(controls.preferences.options.theme)

    def _build_appearance_tab(self):
        page = QWidget()
        page.setObjectName("tabPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 16, 12, 16)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        size_label = _form_label("角色尺寸")
        size_label.setMinimumWidth(size_label.fontMetrics().horizontalAdvance("额度自动刷新"))
        form.addRow(size_label, self.pet_size)
        form.addRow(_form_label("待机活跃度"), self.activity)
        form.addRow(_form_label("星盘配色"), self.theme)
        form.addRow(_form_label("双击桌宠"), self.double_click)
        form.addRow(_form_label("中键点击"), self.middle_click)
        layout.addLayout(form)

        layout.addWidget(_divider())

        toggles = QVBoxLayout()
        toggles.setSpacing(10)
        toggles.addWidget(self.top)
        toggles.addWidget(self.peek)
        toggles.addWidget(self.follow_cursor)
        toggles.addWidget(self.fullscreen_yield)
        yield_hint = _hint("仅在角色所在屏幕有全屏应用时让位")
        yield_hint.setContentsMargins(31, 0, 0, 0)
        toggles.addWidget(yield_hint)
        layout.addLayout(toggles)
        layout.addStretch(1)
        return page

    def _build_system_tab(self):
        page = QWidget()
        page.setObjectName("tabPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 16, 12, 16)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.addRow(_form_label("额度自动刷新"), self.refresh)
        layout.addLayout(form)

        layout.addWidget(_divider())

        toggles = QVBoxLayout()
        toggles.setSpacing(10)
        toggles.addWidget(self.autostart)
        self.autostart_hint.setContentsMargins(31, 0, 0, 0)
        toggles.addWidget(self.autostart_hint)
        toggles.addSpacing(4)
        toggles.addWidget(self.hidden)
        layout.addLayout(toggles)
        layout.addWidget(_divider())
        layout.addWidget(self.enable_keys)
        layout.addWidget(_hint("点击录制，使用 Ctrl、Alt、Shift 中至少两个，加字母、数字、F1–F11 或空格。"))
        keys = QFormLayout()
        for name, edit in self.edits.items():
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            clear = QPushButton("清除")
            clear.setAccessibleName("清除" + hotkeys.LABELS[name])
            clear.setAutoDefault(False)
            clear.clicked.connect(lambda checked=False, field=edit: field.set_combo(""))
            row.addWidget(clear)
            keys.addRow(_form_label(hotkeys.LABELS[name]), row)
        layout.addLayout(keys)
        status_row = QHBoxLayout()
        status_row.addWidget(self.key_status, 1)
        status_row.addWidget(self.retry_keys, 0, Qt.AlignTop)
        layout.addLayout(status_row)
        layout.addStretch(1)
        return page

    def _build_migration_tab(self):
        page = QWidget()
        page.setObjectName("tabPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 16, 12, 16)
        layout.setSpacing(12)
        layout.addWidget(self._migration_card(
            "导入旧版设置",
            "从 JSON 文件中选择要沿用的设置",
            self.import_button,
        ))
        self.export_backup_button = QPushButton("导出备份…")
        self.restore_backup_button = QPushButton("恢复备份…")
        self.export_backup_button.clicked.connect(self.export_backup)
        self.restore_backup_button.clicked.connect(self.restore_backup)
        history_desc = "只读打开白龙 SQLite 记录，去重后合并至本机"
        if not self.history_import_button.isEnabled():
            history_desc += "（当前为本地演示模式，未启用额度历史）"
        layout.addWidget(self._migration_card(
            "导入旧版白龙额度历史",
            history_desc,
            self.history_import_button,
        ))
        layout.addWidget(self._migration_card(
            "本机数据备份与恢复", "包含偏好、陪伴、专注与手记。聊天、预设、额度组和登录启动项不随备份迁移。",
            self.export_backup_button, self.restore_backup_button))
        self.update_check_button = QPushButton("检查更新…")
        self.update_check_button.clicked.connect(self.show_updates)
        self.onboarding_button = QPushButton("查看上手引导…")
        self.onboarding_button.clicked.connect(self.show_guide)
        layout.addWidget(self._migration_card(
            "版本与上手引导", "手动查询官方发布，或重看菜单、贴边与造型说明。",
            self.update_check_button, self.onboarding_button))
        self.diagnostics_button = QPushButton("查看诊断摘要…")
        self.diagnostics_button.clicked.connect(self.show_diagnostics)
        layout.addWidget(self._migration_card(
            "本机诊断摘要", "检查运行环境、记录状态与热键冲突，不含聊天内容或服务地址。",
            self.diagnostics_button))
        layout.addStretch(1)
        return page

    @staticmethod
    def _migration_card(title_text, description, *buttons):
        card = QFrame()
        card.setObjectName("infoCard")
        body = QVBoxLayout(card)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(8)
        title = QLabel(title_text)
        title.setObjectName("cardTitle")
        desc = _hint(description)
        row = QHBoxLayout()
        for button in buttons:
            row.addWidget(button)
        row.addStretch(1)
        body.addWidget(title)
        body.addWidget(desc)
        body.addSpacing(2)
        body.addLayout(row)
        return card

    def set_theme(self, theme):
        self.setStyleSheet(card_style(theme))
        for control in self._themed_controls:
            control.set_theme(theme)

    def set_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))
        self.errors.setVisible(bool(text))
        self.errors.verticalScrollBar().setValue(0)

    def update_status(self):
        manager = self.controls.hotkeys
        if not manager:
            self.key_status.setText("当前实例未启用热键服务")
            self.retry_keys.setEnabled(False)
            return
        prefs = self.controls.preferences
        saved = {n: c for n, c in prefs.hotkeys.items() if prefs.hotkeys_enabled and c}
        self.retry_keys.setEnabled(not manager.recording and (bool(manager.conflicts) or manager.active != saved))
        lines = [f"{hotkeys.LABELS[n]} · {v}" for n, v in manager.active.items()]
        lines += [f"{hotkeys.LABELS[n]} · {v}" for n, v in manager.conflicts.items()]
        self.key_status.setText("实际生效及冲突\n" + "\n".join(lines) if lines else "当前无生效热键")

    def retry_hotkeys(self):
        manager = self.controls.hotkeys
        if not manager:
            return
        self.set_recorder(None)
        prefs = self.controls.preferences
        error = manager.apply(prefs.hotkeys_enabled, prefs.hotkeys, startup=True)
        self.update_status()
        self.set_error(error)

    def set_recorder(self, edit):
        if self.recorder is edit:
            return
        if self.recorder:
            self.recorder.set_combo(self.recorder.combo)
        previous, self.recorder = self.recorder, edit
        for field in (previous, edit):
            if field:
                field.setProperty("recording", field is edit)
                field.style().unpolish(field)
                field.style().polish(field)
                field.update()
        manager = self.controls.hotkeys
        if manager:
            error = manager.record(edit is not None)
            if error:
                self.set_error(error)
        self.update_status()

    def hideEvent(self, event):
        self.set_recorder(None)
        super().hideEvent(event)

    def open_current(self):
        self.set_recorder(None)
        prefs = self.controls.preferences
        self.enable_keys.setChecked(prefs.hotkeys_enabled)
        for name, edit in self.edits.items():
            edit.set_combo(prefs.hotkeys[name])
        self.update_status()
        options = prefs.options
        self.set_theme(options.theme)
        self.pet_size.setCurrentIndex(max(0, self.pet_size.findData(options.pet_size)))
        self.activity.setCurrentIndex(max(0, self.activity.findData(options.activity)))
        self.theme.setCurrentIndex(max(0, self.theme.findData(options.theme)))
        for name in ("double_click", "middle_click"):
            combo = getattr(self, name)
            combo.setCurrentIndex(combo.findData(getattr(self.controls.preferences, name)))
        self.top.setChecked(options.always_on_top)
        self.peek.setChecked(options.random_peek)
        self.follow_cursor.setChecked(options.follow_cursor)
        self.fullscreen_yield.setChecked(options.fullscreen_yield)
        self.refresh.setCurrentIndex(max(0, self.refresh.findData(options.refresh_minutes)))
        self.installed = login_start.managed_executable()
        self.autostart.setEnabled(bool(self.installed))
        tip = "" if self.installed else "请使用 Antigravity Pet 安装程序完成安装后再开启此选项"
        hint = "已关联当前安装版本" if self.installed else "请使用 Antigravity Pet 安装程序完成安装后再开启此选项"
        try:
            self.autostart.setChecked(bool(self.installed and login_start.enabled(self.installed)))
        except OSError:
            self.installed = None
            self.autostart.setEnabled(False)
            tip = "系统启动目录不可用"
            hint = "系统启动目录不可用"
        self.autostart.setToolTip(tip)
        self.autostart_hint.setText(hint)
        self.autostart_hint.setEnabled(self.autostart.isEnabled())
        self.hidden.setChecked(options.start_hidden)
        self.hidden.setEnabled(self.controls.tray is not None)
        self.set_error("")
        self.tabs.setCurrentIndex(0)
        self.show()
        self.raise_()
        self.activateWindow()

    def commit(self):
        options = replace(
            self.controls.preferences.options,
            theme=self.theme.currentData(),
            pet_size=self.pet_size.currentData(),
            activity=self.activity.currentData(),
            always_on_top=self.top.isChecked(),
            random_peek=self.peek.isChecked(),
            follow_cursor=self.follow_cursor.isChecked(),
            fullscreen_yield=self.fullscreen_yield.isChecked(),
            refresh_minutes=self.refresh.currentData(),
            start_hidden=self.hidden.isChecked(),
        )
        prefs = self.controls.preferences
        pending = {"double_click": self.double_click.currentData(),
                   "middle_click": self.middle_click.currentData()}
        if any(action not in quick_actions.MOUSE_ACTIONS for action in pending.values()):
            self.set_error("无效的鼠标动作")
            return
        self.set_recorder(None)
        try:
            bindings = hotkeys.normalize({n: e.combo for n, e in self.edits.items()})
        except ValueError as error:
            self.set_error(str(error))
            return
        enabled = self.enable_keys.isChecked()
        manager = self.controls.hotkeys
        desired = {n: c for n, c in bindings.items() if enabled and c}
        changing = (enabled, bindings) != (prefs.hotkeys_enabled, prefs.hotkeys)
        snapshot = prefs.settings_snapshot()
        if manager and (changing or bool(manager.conflicts) or manager.active != desired):
            original = manager.snapshot()
            error = manager.apply(enabled, bindings)
            self.update_status()
            if error:
                self.set_error(error)
                return
        else:
            original = None

        previous_login = None
        try:
            for name, action in pending.items():
                if not prefs.save_interaction(name, action):
                    raise OSError("无法保存鼠标动作")
            if not prefs.save_hotkeys(enabled, bindings):
                raise OSError("无法保存热键")
            if not prefs.save(options):
                raise OSError("无法保存设置")
            if self.installed:
                current = login_start.enabled(self.installed)
                if current != self.autostart.isChecked():
                    previous_login = current
                    login_start.configure(self.installed, not current)
        except (OSError, subprocess.SubprocessError) as error:
            failures = []
            if previous_login is not None:
                try:
                    if login_start.enabled(self.installed) != previous_login:
                        login_start.configure(self.installed, previous_login)
                except (OSError, subprocess.SubprocessError):
                    failures.append("登录启动项")
            try:
                restored = prefs.restore_settings(snapshot)
            except OSError:
                restored = False
            if not restored:
                failures.append("设置文件")
            if original:
                failed = manager.restore(original)
                if failed:
                    failures.append(failed)
            self.update_status()
            message = "无法更新登录启动项" if self.installed and isinstance(error, subprocess.SubprocessError) else str(error)
            self.set_error((message or "无法保存设置") + ("。恢复失败 " + "，".join(failures) if failures else ""))
            return
        self.controls.apply_options()
        self.accept()

    def show_guide(self):
        from onboarding import show_guide
        show_guide(self.controls, self)

    def show_updates(self):
        from update_check import UpdateDialog
        dialog = UpdateDialog(self)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def show_diagnostics(self):
        from diagnostics_report import DiagnosticsDialog
        dialog = DiagnosticsDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def export_backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出本机备份", "pet-backup.json", "JSON (*.json)")
        if path:
            try:
                backup.export(self.controls, path)
                self.set_error("已导出本机备份")
            except (ValueError, OSError):
                self.set_error("无法导出。请检查记录完整性、文件大小或目标路径。")

    def restore_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "恢复本机备份", "", "JSON (*.json)")
        if not path:
            return
        try:
            preview = backup.Preview(self, backup.read_limited(path))
            dialog = QDialog(self)
            dialog.setWindowTitle("确认恢复本机数据")
            dialog.setMinimumWidth(372)
            dialog.setStyleSheet(card_style(self.controls.preferences.options.theme))
            layout = QVBoxLayout(dialog)
            layout.setContentsMargins(20, 20, 20, 16)
            layout.setSpacing(12)
            title = QLabel("确认恢复本机数据")
            title.setObjectName("dialogTitle")
            layout.addWidget(title)
            card = QFrame()
            card.setObjectName("infoCard")
            body = QVBoxLayout(card)
            body.setContentsMargins(16, 12, 16, 12)
            body.setSpacing(8)
            summary = QLabel("将替换：" + "、".join(backup.LABELS[n] for n in preview.names))
            summary.setWordWrap(True)
            body.addWidget(summary)
            if backup.damaged(self.controls).intersection(preview.names):
                warn = QLabel("将覆盖当前已损坏的本地记录")
                warn.setWordWrap(True)
                body.addWidget(warn)
            keep = _hint("未列出的数据、聊天预设和额度组将保留")
            body.addWidget(keep)
            layout.addWidget(card)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.setLayoutDirection(Qt.RightToLeft)
            ok_btn = buttons.button(QDialogButtonBox.Ok)
            ok_btn.setText("确认恢复")
            ok_btn.setObjectName("primaryButton")
            ok_btn.setLayoutDirection(Qt.LeftToRight)
            cancel_btn = buttons.button(QDialogButtonBox.Cancel)
            cancel_btn.setText("取消")
            cancel_btn.setObjectName("ghostButton")
            cancel_btn.setLayoutDirection(Qt.LeftToRight)
            cancel_btn.setDefault(True)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            accepted = dialog.exec()
            dialog.deleteLater()
            if accepted:
                preview.confirm()
        except backup.RestoreError as error:
            self.set_error(str(error))
        except (ValueError, OSError):
            self.set_error("备份无效或文件不可访问，请检查后重试。")

    def refresh_restored(self, sections):
        c = self.controls
        self._migration_generation += 1
        for parent in (self, c.book, c.companion):
            if parent is not None:
                for dialog in parent.findChildren(QDialog):
                    dialog.reject()
        if c.chat:
            c.chat._name_generation += 1
            dialog, c.chat._name_dialog = c.chat._name_dialog, None
            if dialog:
                dialog.reject()
                dialog.deleteLater()
        if "memory_book" in sections:
            c.pet.book.revision += 1
            if c.book:
                c.book.reload()
        if "focus" in sections or "preferences" in sections:
            c.focus_session.celebrated_day = None
            c.focus_session.sync()
        if c.companion:
            c.companion.refresh()
            c.companion.refresh_focus()
        if "preferences" in sections:
            c.apply_options()
        self.open_current()
        self.tabs.setCurrentIndex(1 if c.hotkeys and c.hotkeys.conflicts else 2)
        self.set_error("恢复完成，请检查热键冲突" if c.hotkeys and c.hotkeys.conflicts else "恢复完成")

    def choose_import(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择旧设置", "", "JSON 设置 (*.json)")
        if not path:
            return
        try:
            with Path(path).open("rb") as stream:
                data = stream.read(65_537)
            if len(data) > 65_536:
                raise ValueError("Settings exceed the import limit")
            old = json.loads(data.decode("utf-8-sig"))
            if not isinstance(old, dict):
                raise ValueError("Expected a settings object")
        except (OSError, ValueError):
            self.set_error("无法读取设置文件")
            return
        group_text = None
        sibling = Path(path).parent / "dual-mode" / "quota-group.txt"
        try:
            if sibling.is_file() and not sibling.is_symlink():
                with sibling.open("rb") as stream:
                    group_text = stream.read(256).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            group_text = None
        adapted, _ = adapt_legacy_settings(old, quota_group_text=group_text)
        self.open_import_preview(adapted).exec()

    def open_import_preview(self, old):
        current = self.controls.preferences.options
        card = self.controls.pet.quota_ui
        groups = () if card is None else tuple(card.groups.itemText(i) for i in range(card.groups.count()))
        plan = preview_preferences(old, asdict(current), groups)
        dialog = QDialog(self)
        dialog.setWindowTitle("设置迁移预览")
        dialog.setMinimumWidth(392)
        dialog.setStyleSheet(card_style(current.theme))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)

        title = QLabel("设置迁移预览")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        card_frame = QFrame()
        card_frame.setObjectName("infoCard")
        rows = QFormLayout(card_frame)
        rows.setContentsMargins(16, 12, 16, 12)
        rows.setHorizontalSpacing(16)
        rows.setVerticalSpacing(8)
        for key, field in plan.fields.items():
            if field.fallback_reason:
                text = f"保留当前设置 · {FALLBACK[field.fallback_reason]}"
            elif key == "theme":
                text = "浅薰衣草" if field.suggested_value == "light" else "夜紫"
            elif key == "refresh_minutes":
                text = f"每 {field.suggested_value} 分钟" if field.suggested_value else "仅手动"
            elif isinstance(field.suggested_value, bool):
                text = "开启" if field.suggested_value else "关闭"
            else:
                text = str(field.suggested_value)
            value_label = QLabel(text)
            value_label.setTextFormat(Qt.PlainText)
            value_label.setWordWrap(True)
            rows.addRow(_form_label(IMPORT_LABELS[key]), value_label)
        layout.addWidget(card_frame)
        if plan.unknown_keys:
            layout.addWidget(_hint(f"有 {len(plan.unknown_keys)} 项超出可迁移范围"))

        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        apply = buttons.button(QDialogButtonBox.Apply)
        apply.setText("应用到当前设置")
        apply.setObjectName("primaryButton")
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setText("取消")
        cancel.setObjectName("ghostButton")
        buttons.rejected.connect(dialog.reject)
        changes = {name: field.suggested_value for name, field in plan.fields.items()
                   if field.fallback_reason is None}
        apply.setEnabled(bool(changes))
        layout.addWidget(buttons)

        generation = getattr(self, "_migration_generation", 0)

        def commit_preview():
            if generation != getattr(self, "_migration_generation", 0):
                return
            if not self.controls.preferences.save(replace(self.controls.preferences.options, **changes)):
                self.set_error("无法保存迁移设置")
                dialog.reject()
                return
            self.controls.apply_options()
            if "quota_group" in changes:
                if card:
                    card.preferred_group = changes["quota_group"]
                    card.update_readings()
                    selected = card.group
                else:
                    selected = changes["quota_group"]
                self.controls.pet.quota_alerts.select(selected)
            self.open_current()
            dialog.accept()

        apply.clicked.connect(commit_preview)
        return dialog

    def choose_history_import(self):
        client = self.controls.pet.quota_client
        if client is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择旧版额度数据库", "", "SQLite 数据库 (*.sqlite3 *.db)",
        )
        if not path:
            return
        try:
            preview = preview_bailong_history(Path(path), client.history_path)
        except (OSError, ValueError) as exc:
            self.set_error(f"无法读取旧版额度数据库：{exc}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("导入旧版额度历史预览")
        dialog.setMinimumWidth(416)
        dialog.setStyleSheet(card_style(self.controls.preferences.options.theme))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)

        title = QLabel("导入旧版额度历史预览")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        card_frame = QFrame()
        card_frame.setObjectName("infoCard")
        body = QVBoxLayout(card_frame)
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(8)
        lines = (
            f"读取 AG 记录：{preview.source_rows} 行（{preview.source_snapshots} 个时刻）",
            f"去重压缩候选：{preview.candidate_snapshots} 条",
            f"新增：{preview.new_snapshots} 条 · 已有重复：{preview.duplicate_snapshots} 条",
            f"跳过异常行：{preview.skipped_rows} 行",
            f"包含模型组：{', '.join(preview.groups) or '无'}",
            f"时间范围：{preview.earliest or '—'} 至 {preview.latest or '—'}",
        )
        for text in lines:
            label = QLabel(text)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            body.addWidget(label)
        layout.addWidget(card_frame)

        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        apply = buttons.button(QDialogButtonBox.Apply)
        apply.setText("导入到历史记录")
        apply.setObjectName("primaryButton")
        apply.setEnabled(preview.new_snapshots > 0)
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setText("取消")
        cancel.setObjectName("ghostButton")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        generation = getattr(self, "_migration_generation", 0)

        def commit_history():
            if generation != getattr(self, "_migration_generation", 0):
                return
            try:
                import_bailong_history(Path(path), client.history_path)
                client.history = read_history(client.history_path)
                client.history_error = ""
            except (OSError, ValueError) as exc:
                self.set_error(f"导入旧版额度历史失败：{exc}")
                dialog.reject()
                return
            if self.controls.pet._quota_ui is not None:
                self.controls.pet.quota_ui.update_readings()
            dialog.accept()

        apply.clicked.connect(commit_history)
        dialog.exec()


class DesktopControls:
    def __init__(self, pet, preferences):
        self.pet = pet
        self.preferences = preferences
        self.tray = None
        self.menu = None
        self._settings = None
        self._onboarding_shown = False
        self._wardrobe_open = False
        self._cycling_costume = False
        self.hotkeys = None
        self.book = None
        self.companion = None
        self.chat = None
        self.tokens = None
        self.focus_session = FocusSession(self)
        self.fullscreen_controller = FullscreenYieldController(
            enabled=preferences.options.fullscreen_yield,
            user_hidden=preferences.options.start_hidden,
        )
        self.yield_snapshot = None
        self.restore_generation = 0
        self.pending_restore = None
        self._fullscreen_probe = is_pet_monitor_fullscreen
        self.care = Care(self)
        self.fullscreen_timer = QTimer(pet)
        self.fullscreen_timer.setInterval(1500)
        self.fullscreen_timer.timeout.connect(self.poll_fullscreen)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(tray_icon(), pet)
            self.tray.setToolTip(pet.windowTitle())
            self.menu = QMenu(pet)
            style_menu(self.menu, preferences.options.theme)
            self.menu.aboutToShow.connect(self.refresh_menu)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self.tray_activated)
        self.apply_options()

    @property
    def settings(self):
        if self._settings is None:
            self._settings = SettingsDialog(self)
        return self._settings

    def start(self, *, allow_hotkeys=False):
        if self.tray:
            self.refresh_menu()
            self.tray.show()
        if allow_hotkeys and self.hotkeys is None:
            self.hotkeys = hotkeys.HotkeyManager(self)
            try:
                self.hotkeys.apply(self.preferences.hotkeys_enabled, self.preferences.hotkeys, startup=True)
                QApplication.instance().aboutToQuit.connect(self.hotkeys.close)
            except Exception:
                self.hotkeys.close()
                raise

    def trigger_hotkey(self, name):
        pet = self.pet
        if self.fullscreen_controller.yielded:
            if name == "focus_toggle":
                self.trigger_quick_action(name)
            return
        if not pet.isVisible() and name not in ("find_pet", "toggle_visibility"):
            return
        if pet.isMinimized():
            pet.showNormal()
            if name == "toggle_visibility":
                self.reveal()
                return
        if name == "toggle_visibility":
            if self.tray is not None or not pet.isVisible():
                self.toggle_visibility()
        elif name == "find_pet":
            self.find_pet()
        elif name == "open_chat":
            self.open_chat()
        elif name == "focus_toggle":
            self.trigger_quick_action(name)

    def refresh_menu(self):
        if self.menu is None:
            return
        # QMenu.clear() drops the actions, but nested menus remain children.
        for child in self.menu.findChildren(QMenu, options=Qt.FindDirectChildrenOnly):
            child.close()
            child.setParent(None)
            child.deleteLater()
        self.menu.clear()
        self.menu.setStyleSheet(menu_style(self.preferences.options.theme))
        self.pet.populate_menu(self.menu, from_tray=True)

    def focus_stage(self):
        return quick_actions.focus_stage(self)

    def trigger_quick_action(self, action, *, expected_focus=None):
        if not self.pet.closing:
            quick_actions.trigger(self, action, expected_focus=expected_focus)

    def costume_notice(self, message):
        pet = self.pet
        pet.note("costume_status", message=message)
        if not pet.isVisible():
            return
        if pet.dock:
            pet.wake()
            return
        from companion_personal import ReactionBubble
        if pet.reaction_bubble is None:
            pet.reaction_bubble = ReactionBubble(pet)
        pet.reaction_bubble.present(message, self.preferences.options.theme, important=True)

    def cycle_costume(self):
        from pet_preferences import COSTUMES
        from wardrobe import LABELS, wear
        pet, prefs = self.pet, self.preferences
        if (pet.closing or self._cycling_costume or self._wardrobe_open
                or (self._settings and self._settings.isVisible()) or self.fullscreen_controller.yielded):
            return
        self._cycling_costume = True
        try:
            old, saved = prefs.options, prefs.settings_snapshot()
            start = COSTUMES.index(pet.costume)
            for step in range(1, len(COSTUMES)):
                index = (start + step) % len(COSTUMES)
                key = COSTUMES[index]
                if wear(pet, key, old.match_colors):
                    break
            else:
                self.costume_notice("其他造型暂不可用")
                return
            try:
                ok = prefs.save(replace(old, costume=key))
            except OSError:
                ok = False
            if ok:
                pet.note("quick_costume", costume=key)
                self.costume_notice("已换装 · " + LABELS[index])
                return
            restored = prefs.restore_settings(saved)
            if wear(pet, COSTUMES[start], old.match_colors):
                self.costume_notice("保存失败，已恢复原造型" if restored else "原造型已恢复，设置写入失败")
            elif wear(pet, "original", old.match_colors):
                prefs.options = replace(old, costume="original")
                written = prefs._save_key("appearance/costume", "original")
                self.costume_notice("原造型不可用，已恢复基础造型" + ("" if written and restored else "，设置写入失败"))
            else:
                actual = pet.costume
                prefs.options = replace(old, costume=actual)
                written = prefs._save_key("appearance/costume", actual)
                self.costume_notice("原造型与基础造型均不可用，保留当前造型" + ("" if written else "，设置写入失败"))
        finally:
            self._cycling_costume = False

    def _wardrobe_blocked(self, *, require_visible=False):
        try:
            fullscreen = bool(self._fullscreen_probe(int(self.pet.winId())))
        except (OSError, RuntimeError):
            fullscreen = True
        return (self.pet.closing
                or (self._settings is not None and self._settings.isVisible())
                or QApplication.activeModalWidget() is not None
                or self.fullscreen_controller.yielded or fullscreen
                or (require_visible and (not self.pet.isVisible() or self.pet.isMinimized())))

    def open_wardrobe(self, *, require_visible=False):
        if self._wardrobe_open or self._wardrobe_blocked(require_visible=require_visible):
            return
        self._wardrobe_open = True
        QTimer.singleShot(0, self.pet, lambda: self._show_wardrobe(require_visible=require_visible))

    def _show_wardrobe(self, *, require_visible=False):
        try:
            if self._wardrobe_blocked(require_visible=require_visible):
                return
            from wardrobe import Wardrobe
            dialog = Wardrobe(self.pet)
            self._wardrobe_dialog = dialog
            try:
                dialog.exec()
            finally:
                if getattr(dialog, "job", None):
                    dialog.job.cancel.set()
                    dialog.worker.shutdown()
                    dialog.job.close()
                self._wardrobe_dialog = None
                dialog.deleteLater()
        finally:
            self._wardrobe_open = False

    def appearance_menu(self, parent):
        menu = parent.addMenu("外观")
        options = self.preferences.options
        style_menu(menu, options.theme)
        menu.setEnabled(self._settings is None or not self._settings.isVisible())

        menu.addAction("星穹衣橱…", self.open_wardrobe)
        menu.addAction("切换下一套造型", self.cycle_costume)
        menu.addSeparator()

        def choose(**changes):
            if self.preferences.save(replace(self.preferences.options, **changes)):
                self.apply_options()
            else:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self.pet, "外观", "无法保存外观设置。")

        for key, choices in (
            ("theme", (("深色", "dark"), ("浅色", "light"))),
            ("pet_size", (("标准 · 256 px", 256), ("放大 · 320 px", 320))),
        ):
            for label, value in choices:
                action = menu.addAction(label)
                action.setCheckable(True)
                action.setChecked(getattr(options, key) == value)
                action.triggered.connect(lambda _, k=key, v=value: choose(**{k: v}))
            menu.addSeparator()
        capsule = menu.addAction("桌面显示额度胶囊")
        capsule.setCheckable(True)
        capsule.setChecked(options.show_capsule)
        capsule.triggered.connect(lambda checked: choose(show_capsule=checked))
        menu.addAction("恢复默认外观", lambda: choose(theme="dark", pet_size=256, show_capsule=True, costume="original", match_colors=True))

    def apply_options(self):
        pet = self.pet
        options = self.preferences.options
        from wardrobe import wear
        if not wear(pet, options.costume, options.match_colors):
            wear(pet, "original", False)
        pet.set_pet_size(options.pet_size)
        pet.idle_policy.set_activity(options.activity)
        pet.attention.clear()
        if not options.follow_cursor and pet.action in ("gaze_left", "gaze_right"):
            pet.interrupt_ambient()
        was_visible = pet.isVisible()
        if bool(pet.windowFlags() & Qt.WindowStaysOnTopHint) != options.always_on_top:
            if pet.dock:
                pet.clear_dock()
            pet.setWindowFlag(Qt.WindowStaysOnTopHint, options.always_on_top)
            if was_visible:
                pet.show()
        if self.menu is not None:
            self.menu.setStyleSheet(menu_style(options.theme))
        if pet._quota_ui is not None:
            pet.quota_ui.set_theme(options.theme)
        stars = getattr(pet, "stars", None)
        primary = getattr(stars, "token", None)
        fallback = self.tokens
        for panel in (primary, fallback if fallback is not primary else None):
            if panel is not None and panel._theme != options.theme:
                panel._apply_theme(options.theme)
                panel.refresh_table()
        if self.chat is not None and self.chat._theme != options.theme:
            self.chat.apply_theme(options.theme)
        if stars is not None:
            for surface in stars.windows.values():
                if bool(surface.windowFlags() & Qt.WindowStaysOnTopHint) != options.always_on_top:
                    surface.setWindowFlag(Qt.WindowStaysOnTopHint, options.always_on_top)
            stars.place()
        if self.companion is not None:
            self.companion.apply_theme(options.theme)
        if self.book is not None:
            self.book.apply_theme(options.theme)
        if pet.quota_client:
            periodic = pet.quota_client.periodic
            periodic.stop()
            if not options.refresh_minutes:
                pet.quota_client.retry.stop()
            if options.refresh_minutes:
                periodic.start(options.refresh_minutes * 60_000)
        if pet.dock:
            pet.wake()
        if not options.fullscreen_yield:
            self.cancel_restore()
        yield_action = self.fullscreen_controller.set_enabled(options.fullscreen_yield)
        if yield_action == "show" and not pet.closing:
            self.reveal()
        if options.fullscreen_yield and not pet.closing:
            self.fullscreen_timer.start()
        else:
            self.fullscreen_timer.stop()
        self.focus_session.sync()
        pet.note("preferences", theme=options.theme, pet_size=options.pet_size, activity=options.activity,
                 random_peek=options.random_peek, fullscreen_yield=options.fullscreen_yield,
                 refresh_minutes=options.refresh_minutes, always_on_top=options.always_on_top,
                 start_hidden=options.start_hidden)

    def poll_fullscreen(self):
        pet = self.pet
        if pet.closing or pet.gesture is not None or self.fullscreen_controller.user_hidden:
            return
        if not pet.isVisible() and not self.fullscreen_controller.yielded:
            return
        if not QApplication.screens():
            return
        full = bool(self._fullscreen_probe(int(pet.winId())))
        if full and not self.fullscreen_controller.yielded:
            pet.remember_position()
        action = self.fullscreen_controller.update(full, busy_dragging=pet.gesture is not None)
        if action == "hide":
            pending = self.pending_restore
            self.cancel_restore()
            screen = pet.placement_screen()
            side = pet.dock.side if pet.dock else (pending[1] if pending else "")
            self.yield_snapshot = (pet.pos(), screen, side)
            pet.finish_gesture()
            pet.drop_target = None
            pet.clear_dock()
            if pet._quota_ui is not None:
                pet.quota_ui.hide()
            pet.timer.stop()
            pet.hide()
            pet.note("fullscreen_yield", yielded=True)
        elif action == "show":
            self._restore_from_yield()
            pet.note("fullscreen_yield", yielded=False)

    def cancel_restore(self):
        self.restore_generation += 1
        self.yield_snapshot = self.pending_restore = None

    def screen_removed(self, screen):
        if self.yield_snapshot and self.yield_snapshot[1] == screen:
            self.yield_snapshot = None
        if self.pending_restore and self.pending_restore[0] == screen:
            self.cancel_restore()

    def _restore_from_yield(self):
        snapshot = self.yield_snapshot
        self.cancel_restore()
        pet = self.pet
        if not snapshot or snapshot[1] not in QApplication.screens():
            pet.reconcile_screens()
        else:
            pos, screen, side = snapshot
            pet.move(placement.clamp(pos, screen.availableGeometry(), pet.size()))
            if side in pet.dock_sides and side not in pet.dock_edges(screen):
                self.pending_restore = screen, side
        self._show_pet()
        self._resume_dock(self.restore_generation)

    def _resume_dock(self, generation):
        pet = self.pet
        if generation != self.restore_generation or pet.closing:
            return
        if self.pending_restore:
            screen, side = self.pending_restore
            if (screen in QApplication.screens() and pet.isVisible() and not pet.dock
                    and pet.gesture is None and not pet.drop_target):
                if pet.machine.update().action != Action.IDLE:
                    QTimer.singleShot(100, pet, lambda: self._resume_dock(generation))
                    return
                self.pending_restore = None
                pet.start_dock(side, screen)
            self.pending_restore = None
        pet.remember_position()

    def reveal(self):
        self.cancel_restore()
        self.fullscreen_controller.set_user_hidden(False)
        self._show_pet()
        self.pet.remember_position()

    def _show_pet(self):
        self.pet.show()
        self.pet.wake()
        self.pet.raise_()
        self.pet.sync_surfaces()

    def toggle_visibility(self):
        self.cancel_restore()
        if self.pet.isVisible():
            self.fullscreen_controller.set_user_hidden(True)
            self.pet.finish_gesture()
            self.pet.drop_target = None
            self.pet.clear_dock()
            if self.pet._quota_ui is not None:
                self.pet._quota_ui.hide()
            self.pet.timer.stop()
            self.pet.hide()
        else:
            self.reveal()
        self.pet.note("desktop_visibility", visible=self.pet.isVisible())

    def screen_choices(self):
        screens = QApplication.screens()
        if len(screens) < 2:
            return
        current = self.pet.placement_screen()
        names = [screen.name().strip() for screen in screens]
        count = 0
        for index, screen in enumerate(screens):
            if screen == current:
                continue
            name = names[index]
            if not name or names.count(name) > 1:
                name = f"{name or '屏幕'} {index+1}"
            rect = screen.geometry()
            yield f"移至 {name.replace('&', '&&')} ({rect.width()}×{rect.height()})", screen
            count += 1
            if count == 4:
                break

    def move_to_screen(self, screen, *, event="desktop_move_screen"):
        pet = self.pet
        if screen not in QApplication.screens():
            pet.reconcile_screens()
            return
        self.cancel_restore()
        pet.finish_gesture()
        pet.drag_screen = pet.drop_target = None
        pet.clear_dock(remember=False)
        pet.move(placement.origin(screen.availableGeometry(), pet.size()))
        self.reveal()
        pet.note(event, screen=screen.name())

    def find_pet(self):
        app = QApplication.instance()
        self.move_to_screen(app.screenAt(QCursor.pos()) or app.primaryScreen(), event="desktop_find")

    def open_book(self):
        if self.book is None:
            from book_dialog import BookDialog
            self.book = BookDialog(self.pet)
        self.book.open_current()

    def open_companion(self):
        if self.companion is None:
            from companion_dialog import CompanionDialog
            self.companion = CompanionDialog(self.pet)
        self.companion.open_current()

    def open_tokens(self):
        if getattr(self.pet, "stars", None):
            return self.pet.stars.open(2)
        if self.tokens is None:
            from token_panel import TokenDialog
            self.tokens = TokenDialog(self.pet)
        self.tokens.open_current()

    def open_chat(self):
        if self.chat is None:
            from chat_dialog import ChatDialog
            self.chat = ChatDialog(self.pet)
        self.chat.open_current()

    def view_quota(self):
        self.reveal()
        if self.pet.quota_ui:
            self.pet.quota_ui.open()

    def tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.pet.isVisible() and self.pet.quota_ui:
                self.view_quota()
            elif not self.pet.isVisible():
                self.reveal()

    def close(self):
        if self.hotkeys:
            self.hotkeys.close()
        self.cancel_restore()
        self.fullscreen_timer.stop()
        self.focus_session.close()
        self.care.timer.stop()
        if self.companion is not None:
            self.companion.close()
        if self.book is not None:
            self.book.close()
            self.book.deleteLater()
            self.book = None
        if self.tokens is not None:
            self.tokens.shutdown()
            self.tokens.close()
        if self.chat is not None:
            self.chat.close()
        if self.tray:
            self.tray.hide()
        if self._settings is not None:
            self._settings.close()

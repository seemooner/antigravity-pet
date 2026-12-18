"""Independent Windows tray and desktop settings surfaces."""
from dataclasses import asdict, replace
import json
import subprocess
import login_start
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QLabel, QMenu, QPushButton, QSystemTrayIcon,
                               QVBoxLayout)

from fullscreen_yield import FullscreenYieldController, is_pet_monitor_fullscreen
from legacy_history_import import import_bailong_history, preview_bailong_history
from pet_preferences import ACTIVITY_LEVELS, PET_SIZES, REFRESH_MINUTES
from preferences_import import adapt_legacy_settings, preview_preferences
from quota_history import read_history
from star_card_style import card_style, tray_icon


IMPORT_LABELS = {"theme": "星盘配色", "always_on_top": "角色置顶", "random_peek": "随机探头",
                 "refresh_minutes": "额度刷新", "quota_group": "额度组"}
FALLBACK = {"missing": "旧设置未提供", "invalid": "旧值无效", "unavailable": "额度组不可用"}


class SettingsDialog(QDialog):
    def __init__(self, controls):
        super().__init__(controls.pet)
        self.controls = controls
        self.setWindowTitle("猫娘桌宠设置")
        self.setMinimumWidth(338)
        self.pet_size = QComboBox()
        for size, label in zip(PET_SIZES, ("标准 (256px)", "大尺寸 (320px)")):
            self.pet_size.addItem(label, size)
        self.activity = QComboBox()
        for level, label in zip(ACTIVITY_LEVELS, ("安静", "标准", "活泼")):
            self.activity.addItem(label, level)
        self.theme = QComboBox()
        self.theme.addItem("夜紫", "dark")
        self.theme.addItem("浅薰衣草", "light")
        self.top = QCheckBox("角色保持置顶")
        self.peek = QCheckBox("贴边时随机探头")
        self.fullscreen_yield = QCheckBox("全屏应用时自动让位")
        self.refresh = QComboBox()
        for minutes in REFRESH_MINUTES:
            self.refresh.addItem(f"每 {minutes} 分钟" if minutes else "仅手动", minutes)
        self.autostart = QCheckBox("登录 Windows 后自动启动")
        self.hidden = QCheckBox("启动时隐藏角色到托盘")
        self.error = QLabel()
        import_button = QPushButton("导入设置预览")
        import_button.clicked.connect(self.choose_import)
        history_import_button = QPushButton("导入旧版额度历史")
        history_import_button.setEnabled(controls.pet.quota_client is not None)
        history_import_button.clicked.connect(self.choose_history_import)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.commit)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.section("角色与桌面", (
            ("角色尺寸", self.pet_size),
            ("待机活跃", self.activity),
            ("星盘配色", self.theme),
            ("", self.top),
            ("", self.peek),
            ("", self.fullscreen_yield),
        )))
        layout.addWidget(self.section("AG 与数据", (("额度刷新", self.refresh), ("", history_import_button))))
        layout.addWidget(self.section("系统", (("", self.autostart), ("", self.hidden))))
        layout.addWidget(import_button)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

    @staticmethod
    def section(title, fields):
        box = QGroupBox(title)
        layout = QFormLayout(box)
        for label, field in fields:
            if label:
                field.setAccessibleName(label)
                layout.addRow(label, field)
            else:
                layout.addRow(field)
        return box

    def open_current(self):
        options = self.controls.preferences.options
        self.setStyleSheet(card_style(options.theme))
        self.pet_size.setCurrentIndex(max(0, self.pet_size.findData(options.pet_size)))
        self.activity.setCurrentIndex(max(0, self.activity.findData(options.activity)))
        self.theme.setCurrentIndex(self.theme.findData(options.theme))
        self.top.setChecked(options.always_on_top)
        self.peek.setChecked(options.random_peek)
        self.fullscreen_yield.setChecked(options.fullscreen_yield)
        self.refresh.setCurrentIndex(self.refresh.findData(options.refresh_minutes))
        self.installed = login_start.managed_executable()
        self.autostart.setEnabled(bool(self.installed))
        self.autostart.setToolTip("" if self.installed else "请先用 Install.ps1 安装并启动当前版本")
        try:
            self.autostart.setChecked(bool(self.installed and login_start.enabled(self.installed)))
        except OSError:
            self.installed = None
            self.autostart.setEnabled(False)
            self.autostart.setToolTip("系统启动目录不可用")
        self.hidden.setChecked(options.start_hidden)
        self.hidden.setEnabled(self.controls.tray is not None)
        self.error.clear()
        self.show()
        self.raise_()
        self.activateWindow()

    def commit(self):
        options = replace(self.controls.preferences.options, theme=self.theme.currentData(),
                          pet_size=self.pet_size.currentData(), activity=self.activity.currentData(),
                          always_on_top=self.top.isChecked(), random_peek=self.peek.isChecked(),
                          fullscreen_yield=self.fullscreen_yield.isChecked(),
                          refresh_minutes=self.refresh.currentData(), start_hidden=self.hidden.isChecked())
        try:
            if self.installed and self.autostart.isChecked() != login_start.enabled(self.installed):
                login_start.configure(self.installed, self.autostart.isChecked())
        except (OSError, subprocess.SubprocessError):
            self.error.setText("无法更新登录启动项，请检查当前安装版本或系统策略。")
            return
        if not self.controls.preferences.save(options):
            self.error.setText("无法保存设置")
            return
        self.controls.apply_options()
        self.accept()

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
            self.error.setText("无法读取设置文件")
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
        dialog.setMinimumWidth(344)
        dialog.setStyleSheet(card_style(current.theme))
        layout = QVBoxLayout(dialog)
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
            label = QLabel(f"{IMPORT_LABELS[key]}  {text}")
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        if plan.unknown_keys:
            layout.addWidget(QLabel(f"有 {len(plan.unknown_keys)} 项超出可迁移范围"))
        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        apply = buttons.button(QDialogButtonBox.Apply)
        apply.setText("应用到当前设置")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.rejected.connect(dialog.reject)
        changes = {name: field.suggested_value for name, field in plan.fields.items()
                   if field.fallback_reason is None}
        apply.setEnabled(bool(changes))
        layout.addWidget(buttons)

        def commit_preview():
            if not self.controls.preferences.save(replace(self.controls.preferences.options, **changes)):
                self.error.setText("无法保存迁移设置")
                dialog.reject()
                return
            self.controls.apply_options()
            if card and "quota_group" in changes:
                card.preferred_group = changes["quota_group"]
                card.update_readings()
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
            self.error.setText(f"无法读取旧版额度数据库：{exc}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("导入旧版额度历史预览")
        dialog.setMinimumWidth(360)
        dialog.setStyleSheet(card_style(self.controls.preferences.options.theme))
        layout = QVBoxLayout(dialog)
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
            layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        apply = buttons.button(QDialogButtonBox.Apply)
        apply.setText("导入到历史记录")
        apply.setEnabled(preview.new_snapshots > 0)
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        def commit_history():
            try:
                import_bailong_history(Path(path), client.history_path)
                client.history = read_history(client.history_path)
                client.history_error = ""
            except (OSError, ValueError) as exc:
                self.error.setText(f"导入旧版额度历史失败：{exc}")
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
        self.chat = None
        self.tokens = None
        self.fullscreen_controller = FullscreenYieldController(
            enabled=preferences.options.fullscreen_yield,
            user_hidden=preferences.options.start_hidden,
        )
        self._fullscreen_probe = is_pet_monitor_fullscreen
        self.fullscreen_timer = QTimer(pet)
        self.fullscreen_timer.setInterval(1500)
        self.fullscreen_timer.timeout.connect(self.poll_fullscreen)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(tray_icon(), pet)
            self.tray.setToolTip(pet.windowTitle())
            self.menu = QMenu(pet)
            self.menu.aboutToShow.connect(self.refresh_menu)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self.tray_activated)
        self.apply_options()

    @property
    def settings(self):
        if self._settings is None:
            self._settings = SettingsDialog(self)
        return self._settings

    def start(self):
        if self.tray:
            self.refresh_menu()
            self.tray.show()

    def refresh_menu(self):
        self.menu.clear()
        self.pet.populate_menu(self.menu, from_tray=True)

    def apply_options(self):
        pet = self.pet
        options = self.preferences.options
        pet.set_pet_size(options.pet_size)
        pet.idle_policy.set_activity(options.activity)
        was_visible = pet.isVisible()
        if bool(pet.windowFlags() & Qt.WindowStaysOnTopHint) != options.always_on_top:
            if pet.dock:
                pet.clear_dock()
            pet.setWindowFlag(Qt.WindowStaysOnTopHint, options.always_on_top)
            if was_visible:
                pet.show()
        if pet._quota_ui is not None:
            pet.quota_ui.set_theme(options.theme)
        if pet.quota_client:
            periodic = pet.quota_client.periodic
            periodic.stop()
            if not options.refresh_minutes:
                pet.quota_client.retry.stop()
            if options.refresh_minutes:
                periodic.start(options.refresh_minutes * 60_000)
        if pet.dock:
            pet.wake()
        yield_action = self.fullscreen_controller.set_enabled(options.fullscreen_yield)
        if yield_action == "show" and not pet.closing:
            self.reveal()
        if options.fullscreen_yield and not pet.closing:
            self.fullscreen_timer.start()
        else:
            self.fullscreen_timer.stop()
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
        full = bool(self._fullscreen_probe(int(pet.winId())))
        action = self.fullscreen_controller.update(full, busy_dragging=pet.gesture is not None)
        if action == "hide":
            pet.finish_gesture()
            pet.drop_target = None
            pet.clear_dock()
            if pet._quota_ui is not None:
                pet.quota_ui.hide()
            pet.timer.stop()
            pet.hide()
            pet.note("fullscreen_yield", yielded=True)
        elif action == "show":
            self.reveal()
            pet.note("fullscreen_yield", yielded=False)

    def reveal(self):
        self.fullscreen_controller.set_user_hidden(False)
        self.pet.show()
        self.pet.wake()
        self.pet.raise_()

    def toggle_visibility(self):
        if self.pet.isVisible():
            self.fullscreen_controller.set_user_hidden(True)
            self.pet.finish_gesture()
            self.pet.drop_target = None
            self.pet.clear_dock()
            if self.pet._quota_ui is not None:
                self.pet.quota_ui.hide()
            self.pet.timer.stop()
            self.pet.hide()
        else:
            self.reveal()
        self.pet.note("desktop_visibility", visible=self.pet.isVisible())

    def find_pet(self):
        app = QApplication.instance()
        screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
        self.pet.clear_dock()
        self.pet.move(screen.availableGeometry().center() -
                      QPoint(self.pet.width() // 2, self.pet.height() // 2))
        self.reveal()
        self.pet.note("desktop_find", screen=screen.name())

    def open_tokens(self):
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
        self.fullscreen_timer.stop()
        if self.tokens is not None:
            self.tokens.close()
        if self.chat is not None:
            self.chat.close()
        if self.tray:
            self.tray.hide()
        if self._settings is not None:
            self._settings.close()

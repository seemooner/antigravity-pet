"""First-run detection must precede Pet's creation of companion data."""
import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import costume_paths
from star_card_style import card_style

PROFILE_FILES = ("companion-state-v1.json", "companion-state-v1.focus.json",
                 "companion-state-v1.memory.json", "companion-state-v1.profile.json",
                 "quota-history-v2.json", "quota-history.json", "wardrobe/active.json")


def sample_fresh_profile(prefs):
    try:
        if prefs.onboarding_seen:
            return False
        for path in (prefs.path, *(prefs.path.parent / name for name in PROFILE_FILES)):
            if os.path.lexists(path):
                return False
            # lexists also returns False for access errors.
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            return False
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def wardrobe_hint(prefs):
    from diagnostics_report import _manifest
    try:
        if costume_paths.active(costume_paths.user_wardrobe_root(prefs)):
            return "已索引外部造型，可在星穹衣橱查看并切换造型。"
        if _manifest()[2] == "core-v1":
            return ("轻量本体内置星穹礼服。下载官方 WardrobePack-v1.zip 后，"
                    "可在星穹衣橱离线导入其余 4 套造型。")
    except (OSError, ValueError, RecursionError):
        pass
    return "可在星穹衣橱浏览并切换造型。"


def blocked(controls):
    pet = controls.pet
    try:
        return (not pet.isVisible() or pet.isMinimized() or controls.fullscreen_controller.yielded
                or bool(controls._fullscreen_probe(int(pet.winId())))
                or QApplication.activeModalWidget() is not None
                or (controls._settings is not None and controls._settings.isVisible())
                or controls._wardrobe_open)
    except (OSError, RuntimeError):
        return True


def wardrobe_jump_blocked(controls, *, ignore=()):
    pet = controls.pet
    try:
        if pet.closing:
            return "桌宠正在退出，无法打开星穹衣橱。"
        if not pet.isVisible() or pet.isMinimized():
            return "请先显示桌面上的桌宠后再打开星穹衣橱。"
        if controls.fullscreen_controller.yielded or bool(controls._fullscreen_probe(int(pet.winId()))):
            return "当前处于全屏退让状态，请退出全屏后再打开星穹衣橱。"
        if controls._wardrobe_open:
            return "星穹衣橱已在打开中。"
        modal = QApplication.activeModalWidget()
        if modal is not None and modal not in ignore:
            return "请先关闭其他弹窗后再打开星穹衣橱。"
        if (controls._settings is not None and controls._settings.isVisible()
                and controls._settings not in ignore):
            return "请先关闭桌宠设置后再打开星穹衣橱。"
        return ""
    except (OSError, RuntimeError):
        return "当前状态暂无法打开星穹衣橱。"


def try_show(controls, retries=5):
    pet, prefs = controls.pet, controls.preferences
    if (pet.closing or not pet.persist_position or controls._onboarding_shown
            or prefs.options.start_hidden or prefs.onboarding_seen):
        return
    if blocked(controls):
        if retries:
            QTimer.singleShot(3000, pet, lambda: try_show(controls, retries - 1))
        return
    show_guide(controls)


def show_guide(controls, settings=None):
    dialog = OnboardingDialog(controls, settings)
    dialog.finished.connect(dialog.deleteLater)
    dialog.open()


class OnboardingDialog(QDialog):
    def __init__(self, controls, settings=None):
        super().__init__(settings or controls.pet)
        self.controls, self.settings = controls, settings
        self._discard_confirmed = False
        self.setWindowTitle("上手引导")
        self.setFixedWidth(440)
        self.setStyleSheet(card_style(controls.preferences.options.theme))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        title = QLabel("欢迎使用 Antigravity Pet")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        for heading, text in (
                ("01   右键打开菜单", "右键点击桌宠或托盘图标。三组菜单各有三个入口，可聊天、专注或查看统计。"),
                ("02   拖到屏幕边缘", "拖到屏幕左右边缘松开即可贴边。在「桌宠设置 → 系统」中可按需启用全局快捷键。"),
                ("03   换一套造型", wardrobe_hint(controls.preferences))):
            label = QLabel(heading)
            label.setObjectName("sectionTitle")
            layout.addWidget(label)
            detail = QLabel(text)
            detail.setObjectName("hintLabel")
            detail.setWordWrap(True)
            layout.addWidget(detail)
        self.notice = QLabel()
        self.notice.setObjectName("errorBanner")
        self.notice.setWordWrap(True)
        self.notice.hide()
        layout.addWidget(self.notice)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.wardrobe_button = QPushButton("打开星穹衣橱…")
        self.wardrobe_button.setObjectName("ghostButton")
        self.wardrobe_button.setAutoDefault(False)
        self.wardrobe_button.clicked.connect(self.open_wardrobe)
        row.addWidget(self.wardrobe_button)
        row.addStretch()
        self.start_button = QPushButton("开始使用")
        self.start_button.setObjectName("primaryButton")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.accept)
        row.addWidget(self.start_button)
        self.start_button.setFocus()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.controls._onboarding_shown:
            self.controls._onboarding_shown = True
            self.controls.preferences.mark_onboarding_seen()

    def open_wardrobe(self):
        controls = self.controls
        reason = wardrobe_jump_blocked(controls, ignore=(self, self.settings))
        if reason:
            self._discard_confirmed = False
            self.wardrobe_button.setText("打开星穹衣橱…")
            self.notice.setText(reason)
            self.notice.show()
            return
        if self.settings is not None and not self._discard_confirmed:
            self._discard_confirmed = True
            self.wardrobe_button.setText("放弃改动并打开衣橱")
            self.notice.setText("跳转星穹衣橱将关闭设置并放弃未保存改动，再次点击以继续。")
            self.notice.show()
            return
        self.accept()
        if self.settings is not None:
            self.settings.reject()
        controls.open_wardrobe(require_visible=True)

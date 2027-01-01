"""Whitelisted snapshots of existing objects only. No scans or refresh calls."""
import json
import re
import sys

import PySide6
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QPlainTextEdit, QPushButton, QVBoxLayout)

import diagnostics
from hotkey_schema import LABELS
from memory_schema import FLAGS
from profile_backup import CHOICES, atomic_write, protected, read_limited, unique
from quick_actions import MOUSE_ACTIONS
from star_card_style import card_style


def version(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2,3}", value) else "unknown"


def _manifest():
    if not diagnostics.FROZEN:
        return "source_mode", 0, "source_mode"
    try:
        data = json.loads(read_limited(diagnostics.MANIFEST), object_pairs_hook=unique)
        if isinstance(data, dict) and data.get("asset_layout") == "core-v1" and version(data.get("version")) != "unknown":
            from costume_paths import anchors
            anchors(data)
            return "ok", 3, "core-v1"
        if (isinstance(data, dict) and version(data.get("version")) != "unknown"
                and data.get("asset_layout") in ("wardrobe-v1", "motion-v3", "motion-v2", "motion-v1")
                and isinstance(data.get("assets"), dict) and data["assets"]
                and all(isinstance(v, str) and re.fullmatch("[a-fA-F0-9]{64}", v)
                        for v in data["assets"].values())):
            return "ok", len(data["assets"]), data["asset_layout"]
    except FileNotFoundError:
        return "missing", 0, "unknown"
    except (ValueError, OSError, RecursionError):
        pass
    return "invalid", 0, "unknown"


def manifest():
    return _manifest()[:2]


def window_state(c):
    if c.fullscreen_controller.yielded:
        return "yielded"
    if not c.pet.isVisible():
        return "hidden"
    if c.pet.isMinimized():
        return "minimized"
    if c.pet.dock and c.pet.dock.side in ("left", "right"):
        return "docked_" + c.pet.dock.side
    return "visible"


def choice(value, allowed):
    return next((v for v in allowed if type(v) is type(value) and v == value), "unknown")


def collect(c):
    pet, prefs = c.pet, c.preferences
    options, store, book = prefs.options, c.focus_session.store, pet.book
    snap = pet.companion.snapshot
    screens = {}
    for i, screen in enumerate(QApplication.screens(), 1):
        size = screen.size()
        screens[f"屏幕 {i}"] = [size.width(), size.height(), round(screen.devicePixelRatio(), 2)]
    quota = pet.quota_client
    token = c.tokens or getattr(getattr(pet, "stars", None), "token", None)
    cache = token.data if token else None
    manager = c.hotkeys
    errors = []
    if manager:
        for name in LABELS:
            _, code = manager.errors.get(name, (None, None))
            if type(code) is int and -1 <= code <= 65535:
                errors.append(f"{name}:{code}")
    status, count, layout = _manifest()
    try:
        from costume_paths import ROOT, active, user_wardrobe_root
        indexed_external = len(active(user_wardrobe_root(prefs), ROOT))
    except (ValueError, OSError):
        indexed_external = 0
    sessions = store.data["total_sessions"]
    return dict(
        app_version=version(diagnostics.VERSION), runtime_mode="frozen" if diagnostics.FROZEN else "source",
        python=".".join(map(str, sys.version_info[:3])), qt_binding=version(PySide6.__version__),
        windows=".".join(map(str, sys.getwindowsversion()[:3])) if sys.platform == "win32" else "unknown",
        manifest=status, asset_count=count, asset_layout=layout,
        verified_costumes_cached=1 + len(getattr(pet, "_verified_costumes", {})),
        external_costumes_indexed=indexed_external, screen_count=len(screens), screens=screens,
        window_state=window_state(c), theme=choice(options.theme, CHOICES["theme"]),
        costume=choice(pet.costume, CHOICES["costume"]), pet_size=choice(options.pet_size, CHOICES["pet_size"]),
        companion="recovered_corrupt" if pet.companion.recovered_from_corrupt else "ok",
        active_days=len(snap.active_days), milestones=len(snap.milestones),
        focus="read_failed" if store.read_failed else "write_failed" if store.write_failed else "ok",
        focus_days=sum(row[1] > 0 for row in store.window(90)),
        sessions=sessions if type(sessions) is int else 0, goal=choice(prefs.focus_goal, CHOICES["focus_goal"]),
        memory_book="read_failed" if book.read_failed else "ok",
        switches=sum(book.data[k] is True for k in FLAGS), diary_days=len(book.data["days"]),
        chat_presets=len(prefs.chat_presets),
        quota="not_initialized" if not quota else "cached" if quota.state.groups else "not_scanned",
        groups=len(quota.state.groups) if quota else 0,
        token="not_initialized" if not token else "not_scanned" if cache is None else "cached",
        token_days=len(cache.get("daily", {})) if cache else 0,
        double_click=choice(prefs.double_click, MOUSE_ACTIONS), middle_click=choice(prefs.middle_click, MOUSE_ACTIONS),
        hotkeys="disabled_instance" if not manager else "on" if prefs.hotkeys_enabled else "off",
        active=len(manager.active) if manager else 0, errors=errors)


def format_report(data):
    return "\n".join(f"{key}  {json.dumps(value, ensure_ascii=False)}" for key, value in data.items())


class DiagnosticsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.controls = parent.controls
        self.setWindowTitle("本机诊断摘要")
        self.resize(540, 480)
        self.setStyleSheet(card_style(self.controls.preferences.options.theme))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(12)
        title = QLabel("本机诊断摘要")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        self.text = QPlainTextEdit(format_report(collect(self.controls)))
        self.text.setReadOnly(True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.text.setTabChangesFocus(True)
        layout.addWidget(self.text)
        self.notice = QLabel("仅包含运行状态与统计计数")
        layout.addWidget(self.notice)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.copy_button = QPushButton("复制脱敏摘要")
        self.copy_button.setObjectName("primaryButton")
        self.copy_button.clicked.connect(self.copy)
        row.addWidget(self.copy_button)
        export = QPushButton("导出文本…")
        export.clicked.connect(self.export)
        row.addWidget(export)
        row.addStretch()
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)

    def copy(self):
        QApplication.clipboard().setText(self.text.toPlainText())
        self.notice.setText("已复制脱敏摘要")

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出诊断摘要", "pet-summary.txt", "文本 (*.txt)")
        if path:
            try:
                atomic_write(path, self.text.toPlainText().encode("utf8"), protected(self.controls))
                self.notice.setText("已导出摘要")
            except (ValueError, OSError):
                self.notice.setText("无法导出，请更换目标文件")

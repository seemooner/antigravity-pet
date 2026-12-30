"""Clickable Windows quota preview, anchored separately from the edge animation."""
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout

from quota_card_state import QuotaSnapshot, project_quota_card
from quota_history_view import HistoryView
from star_card_style import Astrolabe, StyledComboBox, badge_style, card_style

DEMO_GROUPS = {"Gemini": 65, "Claude / GPT": 42}
STATUS_TEXT = {
    "empty": "尚未读取额度",
    "fresh": "已读取 Antigravity 额度",
    "cached": "已恢复上次读数",
    "timeout": "刷新超时",
    "unavailable": "无法启动 Antigravity CLI",
    "unsupported_version": "此 Antigravity CLI 版本暂无额度入口",
    "unsupported_response": "无法识别 Antigravity 返回的额度",
    "read_failed": "Antigravity CLI 读取失败",
    "signed_out": "Antigravity 未登录",
    "offline": "Antigravity 无法连接",
}
PROJECT_STATUS = {
    "cached": "restored",
    "unavailable": "unsupported_response",
    "unsupported_version": "unsupported_response",
    "read_failed": "unsupported_response",
}
_FRESHNESS_OBJECTS = {
    "ok": "freshnessOk",
    "warn": "freshnessWarn",
    "err": "freshnessErr",
    "info": "freshnessInfo",
    "muted": "freshnessMuted",
}
_ERROR_STATUSES = {
    "signed_out", "offline", "timeout", "unavailable",
    "read_failed", "unsupported_version", "unsupported_response",
}


def classify_freshness(state, group_card, refresh_minutes=5, busy=False):
    """Classify quota data freshness for the status pill and astrolabe calm state."""
    if busy:
        return "info", "正在刷新"
    if state is None:
        return "muted", "模拟数据"
    if group_card is None or group_card.source_status == "empty":
        kind = "err" if state.status in _ERROR_STATUSES else "muted"
        return kind, "暂无读数"
    if group_card.source_status == "history_only":
        return "warn", "仅有历史"
    if group_card.source_status in ("timeout_retained", "retained"):
        return "warn", "缓存 · 刷新异常"
    if group_card.source_status == "restored":
        return "warn", "缓存数据"
    if group_card.source_status == "fresh":
        threshold = timedelta(minutes=max(15, (refresh_minutes or 5) * 2))
        if group_card.age is not None and group_card.age >= threshold:
            return "warn", "数据较旧"
        return "ok", "实时最新"
    return "muted", "暂无读数"


class DockQuota:
    def __init__(self, pet, client=None):
        self.pet = pet
        self.client = client
        self.group = ""
        self.preferred_group = pet.preferences.options.quota_group if pet.preferences else ""
        self.group_save_failed = False

        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        self.badge = QToolButton(pet)
        self.badge.setWindowFlags(flags | Qt.WindowDoesNotAcceptFocus)
        self.badge.setAttribute(Qt.WA_ShowWithoutActivating)
        self.badge.setAccessibleName("查看 Antigravity 额度")
        self.badge.setFixedSize(65, 37)
        self.badge.setCursor(Qt.PointingHandCursor)
        self.badge.clicked.connect(self.open)

        self.detail = QDialog(pet, Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.detail.setWindowTitle("星盘额度 · Antigravity" if client else "星盘额度 · 本地测试")
        self.detail.setMinimumWidth(480)
        self.detail.setFocusPolicy(Qt.ClickFocus)

        title = QLabel("额度星盘")
        title.setObjectName("dialogTitle")
        self.freshness_badge = QLabel("模拟数据")
        self.freshness_badge.setObjectName("freshnessMuted")
        self.freshness_badge.setAccessibleName("额度数据时效状态")

        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.freshness_badge)

        self.dial = Astrolabe()
        self.groups = StyledComboBox()
        self.groups.setAccessibleName("额度组")
        self.groups.currentTextChanged.connect(self.select)

        group_label = QLabel("模型组")
        group_label.setObjectName("formLabel")
        group_row = QHBoxLayout()
        group_row.setSpacing(10)
        group_row.addWidget(group_label)
        group_row.addWidget(self.groups, 1)

        reading_panel = QFrame()
        reading_panel.setObjectName("readingPanel")
        reading_layout = QVBoxLayout(reading_panel)
        reading_layout.setContentsMargins(14, 12, 14, 12)
        reading_layout.setSpacing(4)
        self.reading = QLabel()
        self.reading.setTextFormat(Qt.PlainText)
        self.reading.setWordWrap(True)
        self.reading.setAccessibleName("剩余额度和重置时间")
        reading_layout.addWidget(self.reading)

        self.status = QLabel()
        self.status.setObjectName("quotaStatus")
        self.status.setWordWrap(True)
        self.status.setAccessibleName("额度刷新状态")

        details = QVBoxLayout()
        details.setSpacing(10)
        details.addLayout(group_row)
        details.addWidget(reading_panel)
        details.addStretch(1)
        details.addWidget(self.status)

        columns = QHBoxLayout()
        columns.setSpacing(20)
        columns.addWidget(self.dial, 0, Qt.AlignTop)
        columns.addLayout(details, 1)

        layout = QVBoxLayout(self.detail)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(16)
        layout.addLayout(header)
        layout.addLayout(columns)

        self.refresh = QPushButton("刷新额度")
        self.refresh.setObjectName("quotaRefresh")
        close = QPushButton("关闭")
        close.setObjectName("ghostButton")
        close.clicked.connect(self.detail.hide)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        actions.addWidget(close)

        if self.client:
            divider = QFrame()
            divider.setObjectName("divider")
            divider.setFrameShape(QFrame.HLine)
            layout.addWidget(divider)
            self.history_view = HistoryView(self.client)
            layout.addWidget(self.history_view)
            actions.addWidget(self.refresh)
            self.refresh.clicked.connect(self.client.refresh)
            self.client.changed.connect(self.update_readings)

        layout.addLayout(actions)
        self.set_theme("dark")
        self.update_readings()

    def _set_freshness(self, kind, label):
        target_name = _FRESHNESS_OBJECTS[kind]
        self.freshness_badge.setText(f"● {label}")
        if self.freshness_badge.objectName() != target_name:
            self.freshness_badge.setObjectName(target_name)
            style = self.freshness_badge.style()
            style.unpolish(self.freshness_badge)
            style.polish(self.freshness_badge)
        self.freshness_badge.update()

    def set_theme(self, theme):
        self.detail.setStyleSheet(card_style(theme))
        self.badge.setStyleSheet(badge_style(theme))
        self.groups.set_theme(theme)
        self.dial.theme = theme
        self.dial.update()
        if self.client:
            self.history_view.set_theme(theme)

    def select(self, group):
        if not group:
            return
        self.group_save_failed = bool(self.pet.preferences and not self.pet.preferences.select_group(group))
        if not self.group_save_failed:
            self.preferred_group = group
        self.update_readings()

    @staticmethod
    def local_time(value):
        if value is None:
            return "未提供"
        return value.astimezone().strftime("%Y-%m-%d %H:%M:%S %z")

    def update_readings(self):
        state = self.client.state if self.client else None
        refresh_minutes = self.pet.preferences.options.refresh_minutes if self.pet.preferences else 5
        if state:
            history = tuple(dict.fromkeys(
                name for snap in reversed(self.client.history) for name in snap.groups
            ))
            snapshot = QuotaSnapshot(state.updated_at, state.groups) if state.updated_at else None
            choice = self.preferred_group
            if choice not in state.groups and choice not in history:
                choice = next((name for name in (state.groups or history)
                               if "gemini" in name.casefold()), None)
            phase = "refreshing" if self.client.busy else PROJECT_STATUS.get(state.status, state.status)
            card = project_quota_card(
                refresh_status=phase,
                latest_success=snapshot,
                selected_group=choice,
                history_groups=history,
                history_damaged=self.client.history_error == "历史读取失败",
                now=datetime.now(UTC),
            )
            group_card = card.selected
            names = [group.name for group in card.groups]
            self.group = card.selected_group or ""
            freshness_kind, freshness_label = classify_freshness(
                state, group_card, refresh_minutes, busy=self.client.busy
            )
        else:
            group_card = None
            names = list(DEMO_GROUPS)
            self.group = self.preferred_group if self.preferred_group in names else names[0]
            freshness_kind, freshness_label = classify_freshness(None, None, refresh_minutes, busy=False)

        self.main_bucket = group_card.primary_bucket if group_card else None
        self.live_buckets = group_card.buckets if group_card else ()
        self._set_freshness(freshness_kind, freshness_label)
        stale = freshness_kind in ("warn", "err")

        self.groups.blockSignals(True)
        if names != [self.groups.itemText(i) for i in range(self.groups.count())]:
            self.groups.clear()
            self.groups.addItems(names)
        self.groups.setCurrentText(self.group)
        self.groups.blockSignals(False)
        self.groups.setEnabled(bool(names))

        if state:
            status = "正在刷新额度" if self.client.busy else STATUS_TEXT[state.status]
            if self.client.retry.isActive():
                status += " · 将自动重试"
            history_only = group_card is not None and group_card.source_status == "history_only"
            if history_only:
                status = f"仅有历史记录\n{status}"
            if group_card and group_card.updated_at:
                label = "更新时间" if group_card.source_status == "fresh" else "缓存 · 上次成功"
                status += f"\n{label}  {self.local_time(group_card.updated_at)}"
            buckets = group_card.buckets if group_card else ()
            main = group_card.primary_bucket if group_card else None
            percent = f"{main.remaining_fraction:.0%}" if main else "—"
            self.dial.set_reading(
                main.remaining_fraction if main else None,
                {"5h": "5 小时额度", "weekly": "每周额度"}.get(
                    main.window, main.window
                ) if main else "剩余额度",
                stale=stale,
            )
            self.reading.setText(
                "\n\n".join(
                    f"{bucket.window}  剩余 {bucket.remaining_fraction:.0%}"
                    f"\n重置  {self.local_time(bucket.resets_at)}"
                    for bucket in buckets
                ) or "暂无有效额度"
            )
            self.refresh.setEnabled(not self.client.busy)
            if not self.client.busy or self.history_view.group != self.group:
                self.history_view.update_group(self.group)
        else:
            status = "模拟数据"
            percent = f"{DEMO_GROUPS[self.group]}%"
            self.dial.set_reading(DEMO_GROUPS[self.group] / 100, "剩余额度", stale=False)
            self.reading.setText(f"{self.group} 剩余 {percent}")

        if self.group_save_failed:
            status = f"无法保存额度组，已保留之前的选择。\n{status}"
        self.status.setText(status)
        self.badge.setText(percent)
        self.badge.setToolTip(f"{self.group}  {percent} · {freshness_label}\n{status}".strip())
        if self.detail.isVisible():
            self.position_detail()

    def anchor(self):
        side = self.pet.dock.side
        margin = round(self.pet.width() * 0.41)
        x = margin if side == "left" else self.pet.width() - margin - self.badge.width()
        position = self.pet.pos() + QPoint(x, round(self.pet.height() * 26 / 256))
        if self.badge.pos() != position:
            self.badge.move(position)
        if not self.badge.isVisible():
            if not getattr(self.pet, "stars", None):
                self.badge.show()

    def open(self):
        if getattr(self.pet, "stars", None):
            return self.pet.stars.open(1)
        self.open_details()

    def open_details(self):
        if self.pet.dock and not self.pet.edge_policy.quota_click():
            return
        dock = self.pet.dock
        phase = dock.sample(self.pet.pack.tracks, self.pet.now_ms()).phase if dock else None
        self.pet.note("quota_click", group=self.group, dock_phase=phase,
                      side=dock.side if dock else None, badge_pos=[self.badge.x(), self.badge.y()])
        self.position_detail()
        self.detail.show()
        self.detail.raise_()
        self.detail.setFocus()
        self.pet.note("quota_detail", group=self.group, visible=self.detail.isVisible(),
                      dock_phase=phase, side=dock.side if dock else None)

    def position_detail(self):
        self.detail.adjustSize()
        screen = self.pet.dock_screen or self.pet.screen()
        area = screen.availableGeometry()
        if not self.pet.dock:
            x = self.pet.x() + self.pet.width() + 12
            if x + self.detail.width() > area.right() + 1:
                x = self.pet.x() - self.detail.width() - 12
            top = self.pet.y() + round(self.pet.height() * 26 / 256)
        elif self.pet.dock.side == "left":
            x = self.badge.geometry().right() + 12
            top = self.badge.y()
        else:
            x = self.badge.x() - self.detail.width() - 12
            top = self.badge.y()
        x = max(area.left(), min(x, area.right() - self.detail.width() + 1))
        y = max(area.top(), min(top, area.bottom() - self.detail.height() + 1))
        self.detail.move(x, y)

    def hide(self):
        self.badge.hide()
        self.detail.hide()

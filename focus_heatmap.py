"""Read-only focus history and independent daily goal."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGridLayout
from PySide6.QtGui import QColor

from pet_preferences import FOCUS_GOALS
from star_card_style import PALETTES, StyledComboBox


class FocusHeatmap(QWidget):
    def __init__(self, store, preferences):
        super().__init__()
        self.store, self.preferences = store, preferences
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.span = StyledComboBox()
        self.span.setAccessibleName("统计范围")
        for days in (28, 90):
            self.span.addItem(f"近 {days} 天", days)
        bar.addWidget(self.span)
        bar.addStretch()
        bar.addWidget(QLabel("每日目标"))
        self.goal = StyledComboBox()
        self.goal.setAccessibleName("每日专注目标")
        for m in FOCUS_GOALS:
            self.goal.addItem(f"{m} 分钟" if m else "关闭", m)
        bar.addWidget(self.goal)
        root.addLayout(bar)
        self.summary = QLabel()
        self.summary.setObjectName("formLabel")
        root.addWidget(self.summary)
        self.notice = QLabel("目标保存失败，请重试")
        self.notice.hide()
        root.addWidget(self.notice)
        self.grid = QGridLayout()
        self.grid.setSpacing(3)
        root.addLayout(self.grid, 1)
        self.cells = [QWidget(self) for _ in range(90)]
        self.goal.activated.connect(self.save)
        self.span.currentIndexChanged.connect(self.refresh)
        self.apply_theme(preferences.options.theme)

    def save(self, index):
        self.notice.setVisible(not self.preferences.save_focus_goal(self.goal.itemData(index)))
        self.refresh()

    def apply_theme(self, theme):
        self.goal.set_theme(theme)
        self.span.set_theme(theme)
        self.theme = theme
        self.refresh()

    def refresh(self):
        goal = getattr(self.preferences, "focus_goal", 0)
        self.goal.setCurrentIndex(FOCUS_GOALS.index(goal))
        days = self.span.currentData()
        all_rows = self.store.window(90)
        rows = all_rows[-days:] if all_rows else []
        for cell in self.cells:
            self.grid.removeWidget(cell)
            cell.hide()
        if not rows:
            self.summary.setText("专注记录不可用")
            return
        current, best, _ = self.store.streak(goal, rows=all_rows)
        target = f" / {goal}" if goal else ""
        self.summary.setText(f"今日 {rows[-1][2]}{target} 分钟\n连续 {current} 天 · 近 90 天最长 {best} 天")
        accent = QColor(PALETTES[self.theme][5])
        # Reserve fourteen columns even when the range spans only thirteen weeks.
        for col in range(14):
            self.grid.setColumnStretch(col, int(col < (14 if days == 90 else 7)))
        for row in range(7):
            self.grid.setRowStretch(row, int(row < (7 if days == 90 else 4)))
        for i, (day, sessions, minutes) in enumerate(rows):
            if days == 90:
                col, row = divmod(rows[0][0].weekday() + i, 7)
            else:
                row, col = divmod(i, 7)
            cell = self.cells[i]
            hint = f"{day.isoformat()} · {sessions} 轮 · {minutes} 分钟"
            cell.setToolTip(hint)
            cell.setAccessibleName(hint)
            accent.setAlpha(30 if not minutes else min(255, 75 + minutes * 2))
            cell.setStyleSheet(f"background:{accent.name(QColor.HexArgb)}; border-radius:3px;")
            cell.setMinimumHeight(10)
            self.grid.addWidget(cell, row, col)
            cell.show()

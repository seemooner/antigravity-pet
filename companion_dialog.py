"""Offline companionship memorial dialog and themed reset confirmation."""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from companion_calendar import CompanionCalendar
from pet_behavior import MOODS
from companion_state import MILESTONES, memorial_greeting, milestone_progress, stage_progress
from companion_personal import NamesDialog, Personalization, reaction
from star_card_style import PALETTES, TOKENS, card_style


def _repolish(widget):
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _four_point_star(cx: float, cy: float, outer: float, inner: float) -> QPolygonF:
    return QPolygonF([
        QPointF(cx, cy - outer),
        QPointF(cx + inner, cy - inner),
        QPointF(cx + outer, cy),
        QPointF(cx + inner, cy + inner),
        QPointF(cx, cy + outer),
        QPointF(cx - inner, cy + inner),
        QPointF(cx - outer, cy),
        QPointF(cx - inner, cy - inner),
    ])


class StageProgressBar(QWidget):
    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent)
        self._theme = theme
        self._ratio = 0.0
        self._is_max = False
        self.setFixedHeight(14)
        self.setMinimumWidth(180)
        self.setAccessibleName("阶段陪伴进度")

    def set_theme(self, theme: str) -> None:
        if theme != self._theme:
            self._theme = theme
            self.update()

    def set_progress(self, ratio: float, *, is_max: bool = False, accessible_text: str = "") -> None:
        self._ratio = max(0.0, min(1.0, float(ratio)))
        self._is_max = bool(is_max)
        if accessible_text:
            self.setAccessibleName(accessible_text)
        self.update()

    def paintEvent(self, _event) -> None:
        _, _, border, _, _, violet, gold, well = PALETTES[self._theme]
        tok = TOKENS[self._theme]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        pad = 2.0
        track_h = 8.0
        track_y = (self.height() - track_h) / 2.0
        track_rect = QRectF(pad, track_y, max(0.0, self.width() - pad * 2.0), track_h)
        radius = track_h / 2.0

        painter.setPen(QPen(QColor(border), 1.0))
        painter.setBrush(QColor(well))
        painter.drawRoundedRect(track_rect, radius, radius)

        if self._ratio > 0.0:
            fill_w = max(track_h, track_rect.width() * self._ratio)
            fill_w = min(track_rect.width(), fill_w)
            fill_rect = QRectF(track_rect.left(), track_rect.top(), fill_w, track_h)
            fill_color = QColor(gold if self._is_max else violet)
            painter.setPen(Qt.NoPen)
            painter.setBrush(fill_color)
            painter.drawRoundedRect(fill_rect, radius, radius)

            if self._ratio > 0.03:
                cx = min(track_rect.right() - 4.0, max(track_rect.left() + 4.0, fill_rect.right() - 4.0))
                cy = track_rect.center().y()
                painter.setBrush(QColor(tok["on_accent"]))
                painter.drawPolygon(_four_point_star(cx, cy, 3.2, 1.2))


class MilestoneMark(QWidget):
    def __init__(self, parent=None, theme="dark"):
        super().__init__(parent)
        self._theme = theme
        self._achieved = False
        self.setFixedSize(16, 16)

    def set_theme(self, theme: str) -> None:
        if theme != self._theme:
            self._theme = theme
            self.update()

    def set_achieved(self, achieved: bool) -> None:
        achieved = bool(achieved)
        if achieved != self._achieved:
            self._achieved = achieved
            self.update()

    def paintEvent(self, _event) -> None:
        _, _, _, _, _, _, gold, _ = PALETTES[self._theme]
        tok = TOKENS[self._theme]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self._achieved:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(gold))
            painter.drawPolygon(_four_point_star(cx, cy, 6.2, 2.3))
        else:
            painter.setPen(QPen(QColor(tok["tick_minor"]), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), 4.6, 4.6)


class ResetConfirmDialog(QDialog):
    def __init__(self, parent=None, theme="dark", *, focus=False):
        super().__init__(parent)
        self.theme = theme
        self.setWindowTitle("清空专注记录" if focus else "确认重置陪伴记录")
        self.setModal(True)
        self.setFixedWidth(380)
        self.setStyleSheet(card_style(theme))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        heading = QLabel("清空全部专注记录？" if focus else "重置离线陪伴记录？")
        heading.setObjectName("cardTitle")
        layout.addWidget(heading)

        body = QLabel(
            "今日、累计和本次专注统计将清零，包括无法读取的记录。此操作无法恢复。"
            if focus else
            "不会清除专注记录。将清空陪伴天数、当前阶段称呼、互动统计与纪念徽章，且无法恢复。"
            "称呼、反馈设置、额度历史与闲聊配置不受影响。记忆与日记请在同名菜单单独清空。"
        )
        body.setObjectName("formLabel")
        body.setWordWrap(True)
        layout.addWidget(body)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("ghostButton")
        self.cancel_btn.setFocusPolicy(Qt.TabFocus)
        self.cancel_btn.setAccessibleName("取消清空专注记录" if focus else "取消重置陪伴记录")
        self.cancel_btn.setDefault(True)
        self.cancel_btn.setAutoDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)

        self.confirm_btn = QPushButton("确认重置")
        self.confirm_btn.setObjectName("stopButton")
        self.confirm_btn.setFocusPolicy(Qt.TabFocus)
        if focus:
            self.confirm_btn.setText("确认清空")
        self.confirm_btn.setAccessibleName("确认清空专注记录" if focus else "确认重置陪伴记录")
        self.confirm_btn.setAutoDefault(False)
        self.confirm_btn.clicked.connect(self.accept)
        footer.addWidget(self.confirm_btn)

        layout.addLayout(footer)
        self.cancel_btn.setFocus()
        self.adjustSize()


class CompanionDialog(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.theme = pet.preferences.options.theme if pet.preferences else "dark"
        self.profile = getattr(pet, "personal", None) or Personalization(pet.companion.path)
        self._reset_dialog = None
        self.setWindowTitle("陪伴纪念")
        self.setFixedWidth(520)
        self.setFocusPolicy(Qt.StrongFocus)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("陪伴纪念")
        title.setObjectName("dialogTitle")
        subtitle = QLabel("离线记录桌面相伴时光 · 仅保存于本机")
        subtitle.setObjectName("dialogSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)

        self.stage_pill = QLabel()
        self.stage_pill.setObjectName("freshnessInfo")
        self.stage_pill.setAlignment(Qt.AlignCenter)
        header.addWidget(self.stage_pill, 0, Qt.AlignTop | Qt.AlignRight)
        root.addLayout(header)

        # Stage & Stats Card
        stage_card = QFrame()
        stage_card.setObjectName("infoCard")
        stage_layout = QVBoxLayout(stage_card)
        stage_layout.setContentsMargins(16, 12, 16, 12)
        stage_layout.setSpacing(8)

        stage_top = QHBoxLayout()
        stage_top.setSpacing(8)
        self.stage_title = QLabel()
        self.stage_title.setObjectName("cardTitle")
        self.stage_title.setTextFormat(Qt.PlainText)
        stage_top.addWidget(self.stage_title, 1)
        self.feedback_label = QLabel()
        self.feedback_label.setObjectName("hintLabel")
        self.feedback_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        stage_top.addWidget(self.feedback_label, 0)
        stage_layout.addLayout(stage_top)

        self.stage_note = QLabel()
        self.stage_note.setObjectName("formLabel")
        self.stage_note.setWordWrap(True)
        self.stage_note.setTextFormat(Qt.PlainText)
        stage_layout.addWidget(self.stage_note)
        self.blessing = QLabel()
        self.blessing.setObjectName("memorialGreeting")
        self.blessing.setTextFormat(Qt.PlainText)
        self.blessing.setWordWrap(True)
        stage_layout.addWidget(self.blessing)

        progress_col = QVBoxLayout()
        progress_col.setSpacing(4)
        self.progress_bar = StageProgressBar(stage_card, theme=self.theme)
        progress_col.addWidget(self.progress_bar)
        self.progress_hint = QLabel()
        self.progress_hint.setObjectName("hintLabel")
        self.progress_hint.setWordWrap(True)
        progress_col.addWidget(self.progress_hint)
        stage_layout.addLayout(progress_col)

        divider = QFrame()
        divider.setObjectName("divider")
        stage_layout.addWidget(divider)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self.days_value = self._stat_column(stats_row, "陪伴天数")
        self.interactions_value = self._stat_column(stats_row, "累计互动")
        self.first_met_value = self._stat_column(stats_row, "初遇日期")
        stage_layout.addLayout(stats_row)
        self.focus_session = getattr(getattr(pet, "controls", None), "focus_session", None)
        if self.focus_session:
            focus_row = QHBoxLayout()
            focus_row.setSpacing(12)
            self.focus_stats = QLabel()
            self.focus_stats.setObjectName("formLabel")
            self.focus_stats.setWordWrap(True)
            self.focus_stats.setMinimumWidth(0)
            focus_row.addWidget(self.focus_stats, 1)
            self.clear_focus = QPushButton("清空专注记录")
            self.clear_focus.setObjectName("textLink")
            self.clear_focus.setAutoDefault(False)
            self.clear_focus.clicked.connect(self.confirm_focus_reset)
            focus_row.addWidget(self.clear_focus)
            stage_layout.addLayout(focus_row)
        root.addWidget(stage_card)

        # Milestones Card
        milestone_card = QFrame()
        milestone_card.setObjectName("infoCard")
        milestone_layout = QVBoxLayout(milestone_card)
        milestone_layout.setContentsMargins(16, 12, 16, 12)
        milestone_layout.setSpacing(8)

        ms_header = QHBoxLayout()
        self.tabs = QTabBar()
        self.tabs.setAccessibleName("陪伴记录视图")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.addTab("纪念徽章")
        self.tabs.addTab("陪伴日历")
        ms_header.addWidget(self.tabs, 1)
        self.milestone_count = QLabel()
        self.milestone_count.setObjectName("hintLabel")
        self.milestone_count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        ms_header.addWidget(self.milestone_count, 0)
        milestone_layout.addLayout(ms_header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.milestone_tiles = {}
        for idx, spec in enumerate(MILESTONES):
            tile = QFrame()
            tile.setObjectName("milestoneTile")
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(10, 8, 10, 8)
            tile_layout.setSpacing(4)

            top = QHBoxLayout()
            top.setSpacing(6)
            mark = MilestoneMark(tile, theme=self.theme)
            top.addWidget(mark, 0, Qt.AlignVCenter)
            name_label = QLabel(spec.title)
            name_label.setObjectName("milestoneTitleMuted")
            top.addWidget(name_label, 1)
            date_label = QLabel("未解锁")
            date_label.setObjectName("hintLabel")
            date_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            top.addWidget(date_label, 0)
            tile_layout.addLayout(top)

            desc_label = QLabel(spec.description)
            desc_label.setObjectName("hintLabel")
            desc_label.setWordWrap(True)
            tile_layout.addWidget(desc_label)

            grid.addWidget(tile, idx // 2, idx % 2)
            self.milestone_tiles[spec.id] = (tile, mark, name_label, date_label)
        badges = QWidget()
        grid.setContentsMargins(0, 0, 0, 0)
        badges.setLayout(grid)
        self.calendar = CompanionCalendar(pet.companion)
        self.mood_clock = QTimer(self)
        self.mood_clock.setInterval(1000)
        self.mood_clock.timeout.connect(self.refresh_mood)
        self.day_clock = QTimer(self)
        self.day_clock.setInterval(60000)
        self.day_clock.timeout.connect(self.check_date)
        self.pages = QStackedWidget()
        self.pages.addWidget(badges)
        self.pages.addWidget(self.calendar)
        if self.focus_session:
            from focus_heatmap import FocusHeatmap
            self.tabs.addTab("专注记录")
            self.heatmap = FocusHeatmap(self.focus_session.store, pet.preferences)
            self.heatmap.setContentsMargins(0, 4, 0, 4)
            self.pages.addWidget(self.heatmap)
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        self.tabs.currentChanged.connect(self._update_caption)
        milestone_layout.addWidget(self.pages)
        root.addWidget(milestone_card)

        # Quiet Breakdown & Notice
        self.breakdown_label = QLabel()
        self.breakdown_label.setObjectName("hintLabel")
        self.breakdown_label.setWordWrap(True)
        root.addWidget(self.breakdown_label)

        self.notice_label = QLabel()
        self.notice_label.setObjectName("hintLabel")
        self.notice_label.setWordWrap(True)
        self.notice_label.hide()
        root.addWidget(self.notice_label)

        # Footer
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.reset_button = QPushButton("重置记录")
        self.reset_button.setObjectName("textLink")
        self.reset_button.setFocusPolicy(Qt.TabFocus)
        self.reset_button.setAccessibleName("重置离线陪伴记录")
        self.reset_button.clicked.connect(self.confirm_reset)
        footer.addWidget(self.reset_button, 0, Qt.AlignLeft)
        self.personal_button = QPushButton("称呼与反馈")
        self.personal_button.setObjectName("ghostButton")
        self.personal_button.setAutoDefault(False)
        self.personal_button.clicked.connect(self.edit_names)
        footer.addWidget(self.personal_button)

        footer.addStretch(1)

        self.close_button = QPushButton("关闭")
        self.close_button.setObjectName("ghostButton")
        self.close_button.setFocusPolicy(Qt.TabFocus)
        self.close_button.setAccessibleName("关闭陪伴纪念")
        self.close_button.clicked.connect(self.close)
        footer.addWidget(self.close_button, 0, Qt.AlignRight)
        root.addLayout(footer)

        self.apply_theme(self.theme)
        self.refresh()

    @staticmethod
    def _stat_column(parent_layout: QHBoxLayout, caption: str) -> QLabel:
        col = QVBoxLayout()
        col.setSpacing(2)
        cap = QLabel(caption)
        cap.setObjectName("hintLabel")
        val = QLabel()
        val.setObjectName("companionFigure")
        col.addWidget(cap)
        col.addWidget(val)
        parent_layout.addLayout(col, 1)
        return val

    def _update_caption(self):
        self.milestone_count.setText(
            (self._badge_count, "底色为相伴日，线为纪念日",
             "颜色越深，专注越久")[self.tabs.currentIndex()]
        )

    def apply_theme(self, theme: str) -> None:
        self.theme = theme if theme in PALETTES else "dark"
        self.setStyleSheet(card_style(self.theme))
        _, _, _, _, muted, violet, _, _ = PALETTES[self.theme]
        self.tabs.setStyleSheet(f"""
            QTabBar::tab {{ background:transparent; color:{muted}; padding:3px 8px 5px;
                border-bottom:2px solid transparent; }}
            QTabBar::tab:selected {{ color:{violet}; border-bottom-color:{violet}; font-weight:600; }}
            QTabBar::tab:hover {{ color:{violet}; }}
        """)
        if self.focus_session:
            self.heatmap.apply_theme(self.theme)
        self.calendar.theme = self.theme
        if self.calendar.isVisible():
            self.calendar.refresh()
        self.progress_bar.set_theme(self.theme)
        for tile, mark, name_label, _date_label in self.milestone_tiles.values():
            mark.set_theme(self.theme)
            _repolish(tile)
            _repolish(name_label)
        _repolish(self.stage_pill)

    def showEvent(self, event):
        super().showEvent(event)
        self.check_date()
        self.refresh_focus()
        self.day_clock.start()
        self.refresh_mood()
        self.mood_clock.start()

    def hideEvent(self, event):
        self.day_clock.stop()
        self.mood_clock.stop()
        super().hideEvent(event)

    def refresh_mood(self):
        mood = getattr(self.pet, "mood", None)
        label = MOODS[mood.read()] if mood else MOODS["calm"]
        self.feedback_label.setText(f"心情 · {label}   {self.feedback_style}")

    def check_date(self):
        if self.rendered_day != self.calendar.today():
            self.refresh()

    def refresh(self, notice: str = "") -> None:
        self.refresh_focus()
        store = self.pet.companion
        snap = store.snapshot
        prog = stage_progress(snap)
        stage = prog.current
        is_max = prog.next_stage is None

        self.stage_pill.setText(f"阶段 {stage.level} · {stage.name}")
        pill_name = "freshnessWarn" if is_max else "freshnessInfo"
        if self.stage_pill.objectName() != pill_name:
            self.stage_pill.setObjectName(pill_name)
            _repolish(self.stage_pill)

        names = self.profile.names
        self.stage_title.setText(names.pet or stage.title)
        self.feedback_style = stage.feedback_label
        self.refresh_mood()
        last = getattr(self.pet, "last_reaction", None)
        greeting = f"{names.owner}，" if names.owner else ""
        self.rendered_day = self.calendar.today()
        if getattr(self.pet, "last_reaction_day", None) not in (None, self.rendered_day):
            last = None
        tap = getattr(self.pet, "last_tap_track", None)
        self.stage_note.setText(reaction(names, *last, level=stage.level, tap=tap,
                                          chat=getattr(self.pet, "last_chat_cue", None)) if last else greeting + stage.note)
        greeting_line = memorial_greeting(snap, self.rendered_day)
        self.blessing.setText(greeting + greeting_line if greeting_line else "")
        self.blessing.setVisible(bool(greeting_line))

        pct = int(round(prog.ratio * 100))
        self.progress_bar.set_progress(
            prog.ratio,
            is_max=is_max,
            accessible_text=f"阶段陪伴进度 {pct}%：{prog.hint}",
        )
        self.progress_hint.setText(prog.hint)

        self.days_value.setText(f"{snap.active_days_count} 天")
        self.interactions_value.setText(f"{snap.total_interactions} 次")
        self.first_met_value.setText(snap.first_met_date or "尚未记录")

        progress = milestone_progress(snap)
        unlocked = 0
        for spec in MILESTONES:
            tile, mark, name_label, date_label = self.milestone_tiles[spec.id]
            achieved_date = snap.milestones.get(spec.id)
            achieved = achieved_date is not None
            if achieved:
                unlocked += 1
            tile_name = "milestoneTileUnlocked" if achieved else "milestoneTile"
            title_name = "milestoneTitle" if achieved else "milestoneTitleMuted"
            if tile.objectName() != tile_name:
                tile.setObjectName(tile_name)
                _repolish(tile)
            if name_label.objectName() != title_name:
                name_label.setObjectName(title_name)
                _repolish(name_label)
            mark.set_achieved(achieved)
            count, goal = progress[spec.id]
            date_label.setText(achieved_date if achieved else f"{count} / {goal}")
            detail = f"{achieved_date} 点亮" if achieved else f"已完成 {count}，目标 {goal}"
            tile.setAccessibleName(f"{spec.title}，{detail}")
            tile.setToolTip(f"{spec.title} · {detail}")
        self._badge_count = f"已点亮 {unlocked} / {len(MILESTONES)}"
        self._update_caption()
        if self.calendar.isVisible():
            self.calendar.refresh()

        counts = snap.interactions
        self.breakdown_label.setText(
            f"互动明细：轻点 {counts['tap']} · 手动 {counts['manual']} · "
            f"星盘 {counts['quota']} · 探头 {counts['peek']} · 闲聊 {counts['chat']}"
        )

        message = notice
        if not message and store.recovered_from_corrupt:
            message = "检测到记录文件异常，已以全新状态启动"
        if message:
            self.notice_label.setText(message)
            self.notice_label.show()
        else:
            self.notice_label.clear()
            self.notice_label.hide()

        if self.layout():
            self.layout().activate()
        self.resize(self.width(), self.sizeHint().height())

    def open_current(self) -> None:
        theme = self.pet.preferences.options.theme if self.pet.preferences else "dark"
        self.apply_theme(theme)
        self.refresh()
        self.show()
        self.setFocus()
        self.raise_()
        self.activateWindow()

    def edit_names(self):
        title = stage_progress(self.pet.companion.snapshot).current.title
        dialog = NamesDialog(self, self.profile, title, self.theme)
        try:
            if dialog.exec() == QDialog.Accepted:
                self.pet.dismiss_reaction()
                self.refresh()
        finally:
            dialog.deleteLater()

    def refresh_focus(self):
        if self.focus_session:
            self.heatmap.refresh()
            self.focus_stats.setText("\n".join(filter(None, self.focus_session.store.summary())))

    def confirm_focus_reset(self):
        dialog = ResetConfirmDialog(self, self.theme, focus=True)
        try:
            if dialog.exec() == QDialog.Accepted:
                if self.focus_session.store.reset():
                    state = self.focus_session.state
                    state.completed = state.focus_minutes = 0
                    self.refresh("已清空专注记录")
                else:
                    self.refresh("清空失败，原记录未更改")
        finally:
            dialog.deleteLater()

    def confirm_reset(self) -> None:
        dialog = ResetConfirmDialog(self, self.theme)
        self._reset_dialog = dialog
        try:
            accepted = dialog.exec() == QDialog.Accepted
        finally:
            self._reset_dialog = None
            dialog.deleteLater()
        if accepted:
            self.pet.reset_companion()
            self.refresh(notice="已重置离线陪伴记录")

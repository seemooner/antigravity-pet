"""Rolling local-day view. Reading the calendar never awards presence or points."""
from dataclasses import dataclass
from datetime import date, timedelta

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from companion_state import DAILY_POINT_CAP, MILESTONES, CompanionSnapshot, memorial_greeting
from star_card_style import PALETTES


@dataclass(frozen=True)
class CalendarWindow:
    days: tuple[date, ...]
    active: frozenset[date]
    today_points: int


def calendar_window(snapshot: CompanionSnapshot, today: date) -> CalendarWindow:
    days = tuple(today - timedelta(days=n) for n in reversed(range(28)))
    recorded = set(snapshot.active_days)
    active = frozenset(day for day in days if day.isoformat() in recorded)
    points = snapshot.daily_points_earned if snapshot.daily_points_date == today.isoformat() else 0
    return CalendarWindow(days, active, points)


class CompanionCalendar(QWidget):
    def __init__(self, store, today_provider=date.today):
        super().__init__()
        self.store = store
        self.today = today_provider
        self.theme = "dark"
        self.last_render = None
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(4)
        self.weekdays, self.cells = [], []
        for i in range(35):
            label = QLabel()
            label.setAlignment(Qt.AlignCenter)
            label.setMinimumHeight(20 if i < 7 else 25)
            grid.addWidget(label, i // 7, i % 7)
            (self.weekdays if i < 7 else self.cells).append(label)
        self.summary = QLabel()
        self.summary.setObjectName("hintLabel")
        grid.addWidget(self.summary, 5, 0, 1, 7)
        self.clock = QTimer(self)
        self.clock.setInterval(60000)
        self.clock.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.clock.start()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def refresh(self):
        today = self.today()
        snap = self.store.snapshot
        key = (today, self.theme, snap.first_met_date, snap.active_days, snap.daily_points_date, snap.daily_points_earned,
               tuple(snap.milestones.items()))
        if key == self.last_render:
            return
        self.last_render = key
        window = calendar_window(snap, today)
        base, _, _, ink, muted, violet, _, _ = PALETTES[self.theme]
        for label, day in zip(self.weekdays, window.days):
            label.setText("周" + "一二三四五六日"[day.weekday()])
            label.setStyleSheet(f"color:{muted};")
        for label, day in zip(self.cells, window.days):
            active = day in window.active
            current = day == today
            if current:
                label.setText("今天")
            elif day.day == 1:
                label.setText(f"{day.month}/1")
            else:
                label.setText(str(day.day))
            status = "有陪伴记录" if active else "暂无记录"
            description = f"{day.isoformat()} {'今天 ' if current else ''}{status}"
            titles = [m.title for m in MILESTONES if snap.milestones.get(m.id) == day.isoformat()]
            if titles:
                description += " · 点亮" + "、".join(titles)
            greeting = memorial_greeting(snap, day)
            if greeting:
                description += " · " + greeting
            label.setAccessibleName(description)
            label.setToolTip(description)
            color = base if active else (ink if current else muted)
            fill = violet if active else "transparent"
            underline = "underline" if titles or greeting else "none"
            label.setStyleSheet(
                f"text-decoration:{underline}; color:{color}; background:{fill}; border-radius:5px;"
                f"font-weight:{600 if active or current else 400};"
            )
        self.summary.setText(
            f"{window.days[0].month}/{window.days[0].day} – {today.month}/{today.day}"
            f"　相伴 {len(window.active)} 天　·　今日陪伴值 {window.today_points} / {DAILY_POINT_CAP}"
        )
        self.setAccessibleName(self.summary.text())

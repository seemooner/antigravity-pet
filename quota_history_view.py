"""Qt controls and plot for measured quota history."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PySide6.QtCore import QPointF, QRectF, Qt, QTimeZone
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from quota_timeline import query_timeline
from star_card_style import PALETTES


def local_timezone():
    try:
        return ZoneInfo(bytes(QTimeZone.systemTimeZoneId()).decode("utf-8"))
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now().astimezone().tzinfo


class HistoryPlot(QWidget):
    def __init__(self):
        super().__init__()
        self.view = None
        self.theme = "dark"
        self.setMinimumSize(320, 138)
        self.setAccessibleName("额度历史曲线")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(PALETTES[self.theme][-1]))
        try:
            self.draw_history(painter)
        finally:
            painter.end()

    def draw_history(self, painter):
        view = self.view
        _, _, border, ink, _, violet, _, _ = PALETTES[self.theme]
        painter.setPen(QColor(ink))
        if view is None or not view.segments:
            painter.drawText(self.rect(), Qt.AlignCenter, "此范围暂无实测额度")
            return

        plot = QRectF(42, 12, self.width() - 54, self.height() - 36)
        dates = view.days
        tz = view.segments[0].points[0].captured_at.tzinfo
        left = datetime.combine(dates[0].day, time.min, tzinfo=tz).timestamp()
        right = datetime.combine(dates[-1].day + timedelta(days=1), time.min, tzinfo=tz).timestamp()
        for proportion in (0, .5, 1):
            y = plot.bottom() - proportion * plot.height()
            painter.setPen(QColor(border))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(3, y-8, 34, 16), Qt.AlignRight | Qt.AlignVCenter,
                             f"{proportion:.0%}")
        painter.drawText(QRectF(plot.left(), plot.bottom()+3, plot.width(), 19),
                         Qt.AlignLeft, dates[0].day.isoformat())
        if len(dates) > 1:
            painter.drawText(QRectF(plot.left(), plot.bottom()+3, plot.width(), 19),
                             Qt.AlignRight, dates[-1].day.isoformat())
        painter.setPen(QPen(QColor(violet), 1.5))
        painter.setBrush(QColor(violet))
        for segment in view.segments:
            previous = None
            for sample in segment.points:
                fraction = (sample.captured_at.timestamp() - left) / (right - left)
                point = QPointF(plot.left() + fraction * plot.width(),
                                plot.bottom() - sample.remaining_fraction * plot.height())
                if previous is not None:
                    painter.drawLine(previous, point)
                painter.drawEllipse(point, 2.1, 2.1)
                previous = point


class HistoryView(QWidget):
    def __init__(self, client):
        super().__init__()
        self.client = client
        self.group = ""
        self.bucket = QComboBox()
        self.bucket.setAccessibleName("历史额度周期")
        self.period = QComboBox()
        self.period.setAccessibleName("历史范围")
        for label, value in (("7 天", "7d"), ("30 天", "30d"), ("全部历史", "all")):
            self.period.addItem(label, value)
        self.summary = QLabel()
        self.summary.setAccessibleName("历史采样数")
        self.plot = HistoryPlot()
        row = QHBoxLayout()
        row.addWidget(QLabel("额度历史"))
        row.addStretch()
        row.addWidget(self.bucket)
        row.addWidget(self.period)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.plot)
        layout.addWidget(self.summary)
        self.bucket.currentIndexChanged.connect(self.update_plot)
        self.period.currentIndexChanged.connect(self.update_plot)

    def update_group(self, group):
        self.group = group
        snapshots = self.client.history
        names = dict.fromkeys(bucket.window for bucket in self.client.state.groups.get(group, ()))
        for snapshot in reversed(snapshots):
            names.update(dict.fromkeys(bucket.window for bucket in snapshot.groups.get(group, ())))
        selected = self.bucket.currentText()
        if list(names) != [self.bucket.itemText(i) for i in range(self.bucket.count())]:
            self.bucket.blockSignals(True)
            self.bucket.clear()
            self.bucket.addItems(list(names))
            self.bucket.setCurrentText(selected if selected in names else
                                       ("5h" if "5h" in names else next(iter(names), "")))
            self.bucket.blockSignals(False)
        self.bucket.setEnabled(bool(names))
        self.update_plot()

    def update_plot(self):
        zone = local_timezone()
        self.plot.view = query_timeline(self.client.history, group=self.group,
                                       window=self.bucket.currentText(), period=self.period.currentData(),
                                       display_tz=zone, now=datetime.now(zone))
        view = self.plot.view
        gaps = sum(len(day.gaps) for day in view.days)
        self.summary.setText(self.client.history_error or f"{len(view.points)} 个实测点 · {gaps} 处缺失")
        self.plot.update()

"""Qt controls and plot for measured quota history."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PySide6.QtCore import QPointF, QRectF, Qt, QTimeZone
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from quota_timeline import query_timeline
from star_card_style import PALETTES, StyledComboBox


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
        self.error_text = ""
        self.setMinimumSize(360, 144)
        self.setAccessibleName("额度历史曲线")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        _, _, border, _, _, _, _, well = PALETTES[self.theme]
        painter.setPen(QPen(QColor(border), 1.0))
        painter.setBrush(QColor(well))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8.0, 8.0)
        try:
            self.draw_history(painter)
        finally:
            painter.end()

    def draw_history(self, painter):
        view = self.view
        _, _, border, _, muted, violet, _, _ = PALETTES[self.theme]
        axis_font = QFont("Segoe UI")
        axis_font.setPixelSize(11)
        painter.setFont(axis_font)
        if self.error_text:
            msg_font = QFont("Microsoft YaHei UI")
            msg_font.setPixelSize(12)
            painter.setFont(msg_font)
            painter.setPen(QColor(muted))
            painter.drawText(self.rect(), Qt.AlignCenter, "历史记录读取失败，请检查文件或稍后刷新")
            return
        if view is None or not view.segments:
            msg_font = QFont("Microsoft YaHei UI")
            msg_font.setPixelSize(12)
            painter.setFont(msg_font)
            painter.setPen(QColor(muted))
            painter.drawText(self.rect(), Qt.AlignCenter, "此范围暂无实测额度 · 刷新或持续运行后将自动记录")
            return

        plot = QRectF(44, 14, self.width() - 60, self.height() - 40)
        dates = view.days
        tz = view.segments[0].points[0].captured_at.tzinfo
        left = datetime.combine(dates[0].day, time.min, tzinfo=tz).timestamp()
        right = datetime.combine(dates[-1].day + timedelta(days=1), time.min, tzinfo=tz).timestamp()
        for proportion in (0, 0.5, 1):
            y = plot.bottom() - proportion * plot.height()
            painter.setPen(QPen(QColor(border), 1.0))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(muted))
            painter.drawText(QRectF(4, y - 8, 34, 16), Qt.AlignRight | Qt.AlignVCenter,
                             f"{proportion:.0%}")
        painter.setPen(QColor(muted))
        painter.drawText(QRectF(plot.left(), plot.bottom() + 6, plot.width(), 18),
                         Qt.AlignLeft, dates[0].day.isoformat())
        if len(dates) > 1:
            painter.drawText(QRectF(plot.left(), plot.bottom() + 6, plot.width(), 18),
                             Qt.AlignRight, dates[-1].day.isoformat())
        painter.setPen(QPen(QColor(violet), 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QColor(violet))
        for segment in view.segments:
            previous = None
            for sample in segment.points:
                fraction = (sample.captured_at.timestamp() - left) / (right - left)
                point = QPointF(
                    plot.left() + fraction * plot.width(),
                    plot.bottom() - sample.remaining_fraction * plot.height(),
                )
                if previous is not None:
                    painter.drawLine(previous, point)
                painter.drawEllipse(point, 2.3, 2.3)
                previous = point


class HistoryView(QWidget):
    def __init__(self, client):
        super().__init__()
        self.client = client
        self.group = ""
        self.bucket = StyledComboBox()
        self.bucket.setAccessibleName("历史额度周期")
        self.period = StyledComboBox()
        self.period.setAccessibleName("历史范围")
        for label, value in (("近 7 天", "7d"), ("近 30 天", "30d"), ("全部历史", "all")):
            self.period.addItem(label, value)
        self.summary = QLabel()
        self.summary.setObjectName("hintLabel")
        self.summary.setAccessibleName("历史采样数")
        self.legend = QLabel("单位：% · 实线为连续观测，留白为未采样或重置")
        self.legend.setObjectName("hintLabel")
        self.plot = HistoryPlot()

        header_label = QLabel("额度历史")
        header_label.setObjectName("sectionTitle")
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(header_label)
        row.addStretch(1)
        row.addWidget(self.bucket)
        row.addWidget(self.period)

        meta = QHBoxLayout()
        meta.setSpacing(8)
        meta.addWidget(self.summary)
        meta.addStretch(1)
        meta.addWidget(self.legend)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(row)
        layout.addWidget(self.plot)
        layout.addLayout(meta)

        self.bucket.currentIndexChanged.connect(self.update_plot)
        self.period.currentIndexChanged.connect(self.update_plot)

    def set_theme(self, theme):
        self.plot.theme = theme
        self.bucket.set_theme(theme)
        self.period.set_theme(theme)
        self.plot.update()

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
        self.plot.view = query_timeline(
            self.client.history,
            group=self.group,
            window=self.bucket.currentText(),
            period=self.period.currentData(),
            display_tz=zone,
            now=datetime.now(zone),
        )
        view = self.plot.view
        gaps = sum(len(day.gaps) for day in view.days)
        self.plot.error_text = self.client.history_error or ""
        self.summary.setText(self.client.history_error or f"{len(view.points)} 个实测点 · {gaps} 处缺失")
        self.plot.update()

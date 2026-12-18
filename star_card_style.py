"""Catgirl quota card palette and instrument-style gauge."""
from math import cos, radians, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


PALETTES = {
    "dark": ("#211d28", "#2e2838", "#453b50", "#f5effa", "#c9bed3",
             "#c4a4f2", "#eec67f", "#32273f"),
    "light": ("#fbf8fd", "#f1eaf7", "#d7c9e2", "#282131", "#62536d",
              "#70509b", "#90601c", "#ede4f5"),
}


def card_style(theme):
    base, surface, border, ink, muted, violet, _, _ = PALETTES[theme]
    return f"""
        QDialog {{ background: {base}; color: {ink}; }}
        QLabel, QCheckBox {{ color: {ink}; }}
        QLabel#quotaStatus {{ color: {muted}; }}
        QComboBox, QSpinBox, QPushButton {{
            background: {surface}; color: {ink}; border: 1px solid {border};
            border-radius: 6px; min-height: 28px; padding: 1px 8px;
        }}
        QComboBox::drop-down {{ width: 22px; }}
        QComboBox QAbstractItemView {{
            background: {surface}; color: {ink};
            selection-background-color: {violet}; selection-color: {base};
        }}
        QPushButton#quotaRefresh {{ background: {violet}; color: {base}; font-weight: 600; }}
        QPushButton:disabled, QComboBox:disabled {{ color: {muted}; background: {base}; }}
        QPushButton:focus, QComboBox:focus {{ border-color: {violet}; }}
        QGroupBox {{
            color: {ink}; border: 1px solid {border}; border-radius: 8px;
            margin-top: 9px; padding: 12px 8px 6px;
        }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
    """


def paint_dial(painter, bounds, theme, fraction, *, detailed):
    _, _, border, ink, _, violet, gold, well = PALETTES[theme]
    painter.setRenderHint(QPainter.Antialiasing)
    center = bounds.center()
    radius = bounds.width() / 2
    painter.setPen(QPen(QColor(border), 1))
    painter.setBrush(QColor(well))
    painter.drawEllipse(bounds)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(violet), 1))
    painter.drawEllipse(bounds.adjusted(4, 4, -4, -4))
    arc = bounds.adjusted(16 if detailed else 6, 16 if detailed else 6,
                          -16 if detailed else -6, -16 if detailed else -6)
    painter.setPen(QPen(QColor(border), 4 if detailed else 2, Qt.SolidLine, Qt.RoundCap))
    painter.drawArc(arc, 225 * 16, -270 * 16)
    if fraction is not None and fraction > 0:
        painter.setPen(QPen(QColor(gold), 4 if detailed else 2, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(arc, 225 * 16, -round(270 * 16 * fraction))
    if detailed:
        for i in range(0, 24):
            angle = radians(i * 15)
            length = 5 if i % 6 == 0 else 2
            painter.setPen(QPen(QColor(gold if i % 6 == 0 else violet), 1))
            p1 = QPointF(center.x() + (radius-6)*cos(angle), center.y() + (radius-6)*sin(angle))
            p2 = QPointF(center.x() + (radius-6-length)*cos(angle),
                         center.y() + (radius-6-length)*sin(angle))
            painter.drawLine(p1, p2)
    else:
        painter.setPen(QPen(QColor(ink), 1.2))
        for a, b in (((-4, 0), (4, 0)), ((0, -4), (0, 4))):
            painter.drawLine(center + QPointF(*a), center + QPointF(*b))


class Astrolabe(QWidget):
    def __init__(self):
        super().__init__()
        self.theme = "dark"
        self.value = None
        self.label = "剩余额度"
        self.setFixedSize(QSize(146, 146))

    def set_reading(self, value, label):
        self.value = value
        self.label = label
        self.setAccessibleName(f"{label} {value:.0%}" if value is not None else "暂无有效额度")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_dial(painter, QRectF(self.rect()).adjusted(4, 4, -4, -4), self.theme, self.value,
                   detailed=True)
        _, _, _, ink, muted, *_ = PALETTES[self.theme]
        painter.setPen(QColor(ink))
        value = QFont("Segoe UI")
        value.setPixelSize(32)
        value.setWeight(QFont.DemiBold)
        painter.setFont(value)
        painter.drawText(QRectF(20, 48, 106, 43), Qt.AlignCenter,
                         f"{self.value:.0%}" if self.value is not None else "—")
        label = self.font()
        label.setPixelSize(12)
        painter.setFont(label)
        painter.setPen(QColor(muted))
        painter.drawText(QRectF(18, 89, 110, 20), Qt.AlignCenter, self.label)
        painter.end()


def tray_icon():
    icon = QIcon()
    for side in (16, 24, 32, 48):
        pixels = QPixmap(side, side)
        pixels.fill(Qt.transparent)
        painter = QPainter(pixels)
        painter.scale(side / 32, side / 32)
        paint_dial(painter, QRectF(1, 1, 30, 30), "dark", .7, detailed=False)
        painter.end()
        icon.addPixmap(pixels)
    return icon

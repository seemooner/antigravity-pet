"""Small transient expressions painted independently of the motion pack."""
from math import sin, pi

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from pet_behavior import pose


def draw_expression(painter, size, track, progress, mood, age_ms, *, blush=True):
    if mood == "calm" or age_ms < 0 or age_ms >= 1750:
        return
    t = age_ms / 1750
    amount = min(1., t * 8, (1-t)*4)
    dx, dy, roll, _, _ = pose(track, progress)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(size/320, size/320)
    painter.setOpacity(amount)
    if blush and mood in ("shy", "fond") and track in ("pat", "shy", "idle"):
        painter.save()
        painter.translate(179+dx, 97+dy)
        painter.rotate(roll*57.3 - 6)
        painter.setPen(QPen(QColor("#d05b427b"), 1.5, Qt.SolidLine, Qt.RoundCap))
        for side in (-1, 1):
            for offset in (-4, 0, 4):
                x = side*19 + offset
                painter.drawLine(QPointF(x-1, 11), QPointF(x+1, 7))
        painter.restore()

    painter.translate(250+dx, 61+dy - 14*t + 2*sin(2*pi*t))
    scale = .8 + .2*amount + .09*sin(2*pi*t)
    painter.scale(scale, scale)
    ink = QColor("#493660")
    gold = QColor("#ffe398")
    pink = QColor("#ff99bc")
    blue = QColor("#b7eaff")
    path = QPainterPath()
    fill = gold
    if mood == "shy":
        for x in (-7, 0, 7):
            path.moveTo(x-3, 6)
            path.lineTo(x+3, -6)
        for color, weight in ((ink, 5), (pink, 3)):
            painter.setPen(QPen(color, weight, Qt.SolidLine, Qt.RoundCap))
            painter.drawPath(path)
        painter.restore()
        return
    if mood == "fond":
        fill = pink
        path.moveTo(0, 9)
        path.cubicTo(-20, -3, -6, -14, 0, -6)
        path.cubicTo(6, -14, 20, -3, 0, 9)
        path.closeSubpath()
    elif mood in ("happy", "focused"):
        if mood == "focused":
            fill = blue
        for x, y, r in ((0, 0, 11), (11, -11, 4)):
            path.moveTo(x, y-r)
            for a, b in ((.28, -.28), (1, 0), (.28, .28), (0, 1),
                         (-.28, .28), (-1, 0), (-.28, -.28)):
                path.lineTo(x+r*a, y+r*b)
            path.closeSubpath()
    elif mood == "surprised":
        path.moveTo(-3, -10)
        path.lineTo(3, -10)
        path.lineTo(1.5, 3)
        path.lineTo(-1.5, 3)
        path.closeSubpath()
        path.addEllipse(QPointF(0, 8), 2.6, 2.6)
    else:
        if mood == "curious":
            path.moveTo(-6, -5)
            path.cubicTo(-5, -14, 12, -10, 4, -2)
            path.quadTo(0, 0, 0, 3)
            path.moveTo(0, 9)
            path.lineTo(0, 9.5)
        elif mood == "sleepy":
            fill = blue
            for x, y, r in ((0, 0, 6), (12, -13, 3)):
                path.moveTo(x-r, y-r)
                path.lineTo(x+r, y-r)
                path.lineTo(x-r, y+r)
                path.lineTo(x+r, y+r)
        for color, weight in ((ink, 6), (fill, 3)):
            painter.setPen(QPen(color, weight, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
        painter.restore()
        return
    painter.setBrush(fill)
    painter.setPen(QPen(ink, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPath(path)
    painter.restore()

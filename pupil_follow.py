"""Binocular tracking in the 320 logical pixel reference pose."""
from math import cos, exp, hypot, pi

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter, QPainterPath


def centres(name, phase):
    # Red and gold iris centres measured separately in the original clips.
    if name == "idle":
        rise = 1 - cos(2*pi*phase)
        return ((165.8+.4*rise, 100.4-rise), (194.1+.4*rise, 95.6-rise))
    keys = {
        "gaze_left": ((166,100.4,194,95.6), (164.6,100.5,192.8,95.4),
                      (163,100.7,190.5,94.5), (162,101,189,93.7)),
        "gaze_right": ((166,100.4,194,95.6), (166.7,100,195,95.8),
                       (168.3,99,197.2,96.4), (170.3,98.5,199,96.9)),
    }.get(name)
    if not keys:
        return ()
    t = min(3., max(0., phase*7))
    i = min(2, int(t))
    xy = tuple(a+(b-a)*(t-i) for a,b in zip(keys[i], keys[i+1]))
    return xy[:2], xy[2:]


class Pupils:
    def __init__(self):
        self.clear()

    def clear(self):
        self.offsets = ((0., 0.), (0., 0.))
        self.last = self.moved = self.pointer = None

    def advance(self, now, eyes, point):
        if not eyes:
            self.clear()
            return
        if point is not None and (self.pointer is None or
                hypot(point[0]-self.pointer[0], point[1]-self.pointer[1]) > 2):
            self.pointer, self.moved = point, now
        active = point is not None and now-self.moved < 1250
        dt = 16 if self.last is None else min(80, max(0, now-self.last))
        self.last = now
        gain = 1-exp(-dt/(65 if active else 145))
        result = []
        for (x,y), (ox,oy), reach in zip(eyes, self.offsets, (1.7, 1.35)):
            dx, dy = (self.pointer[0]-x, self.pointer[1]-y) if active else (0., 0.)
            distance = hypot(72, dx, dy)
            result.append((ox+gain*(reach*dx/distance-ox), oy+gain*(1.45*dy/distance-oy)))
        self.offsets = tuple(result)

    def paint(self, painter, image, target, width, eyes):
        scale = width/320
        for (x,y), (dx,dy), rx in zip(eyes, self.offsets, (6., 4.7)):
            if hypot(dx,dy) < .07:
                continue
            painter.save()
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            # A narrow stationary rim protects lashes and the iris outline.
            for radius, weight in ((1., .45), (.79, 1.)):
                clip = QPainterPath()
                rw, rh = rx*radius, 5.6*radius
                clip.addEllipse(QRectF((x-rw)*scale, (y-rh)*scale, 2*rw*scale, 2*rh*scale))
                painter.setClipPath(clip)
                painter.drawImage(target.translated(dx*scale*weight, dy*scale*weight), image)
            painter.restore()

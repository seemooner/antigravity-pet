"""Monitor identity and size-independent desktop placement."""
from dataclasses import dataclass
import math

from PySide6.QtCore import QPoint
from drag_position import clamp_origin


@dataclass(frozen=True)
class Placement:
    screen: str
    rx: float
    ry: float
    dock_side: str = ""
    manufacturer: str = ""
    model: str = ""
    serial: str = ""

    def __post_init__(self):
        if (not all(isinstance(v, str) for v in (self.screen, self.manufacturer, self.model, self.serial))
                or self.dock_side not in ("", "left", "right")
                or any(type(v) not in (int, float) or not 0 <= v <= 1 or not math.isfinite(v)
                       for v in (self.rx, self.ry))):
            raise ValueError("invalid placement")

    def resolve(self, screens):
        if not self.screen.strip():
            return None
        named = [s for s in screens if s.name() == self.screen]
        fingerprint = self.manufacturer, self.model, self.serial
        if any(fingerprint):
            exact = [s for s in named if identity(s) == fingerprint]
            if len(exact) == 1:
                return exact[0]
        return named[0] if len(named) == 1 else None


def identity(screen):
    return tuple(getattr(screen, key, lambda: "")() or ""
                 for key in ("manufacturer", "model", "serialNumber"))


def best_screen(rect, screens):
    def overlap(screen):
        section = rect.intersected(screen.availableGeometry())
        return 0 if section.isEmpty() else section.width() * section.height()
    best = max(screens, key=overlap, default=None)
    return best if best and overlap(best) else None


def clamp(pos, area, size):
    return QPoint(*clamp_origin(pos.x(), pos.y(), size.width(), size.height(),
                                (area.left(), area.top(), area.right()+1, area.bottom()+1)))


def origin(area, size, rx=.5, ry=.5):
    return area.topLeft() + QPoint(round(rx * max(0, area.width()-size.width())),
                                   round(ry * max(0, area.height()-size.height())))


def capture(screen, pos, size, side=""):
    area = screen.availableGeometry()
    offset = clamp(pos, area, size) - area.topLeft()
    return Placement(screen.name(), offset.x()/max(1, area.width()-size.width()),
                     offset.y()/max(1, area.height()-size.height()), side, *identity(screen))

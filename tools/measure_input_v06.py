"""Native Qt synthetic input to window move and first feedback paint, in ms."""
import json
from math import ceil
from pathlib import Path
import sys
from time import perf_counter_ns

from PySide6.QtCore import QEvent, QEventLoop, QPoint, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_v01 import Pet, INTERACTIONS
from transitions import PoseEntries


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class Probe(Pet):
    click = None
    drag = None

    def moveEvent(self, event):
        super().moveEvent(event)
        if self.drag is not None:
            moves.append((perf_counter_ns() - self.drag) / 1e6)
            self.drag = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.click is not None and self.presented and self.presented[0] == self.action and self.action in INTERACTIONS:
            clicks.append((perf_counter_ns() - self.click) / 1e6)
            self.click = None


def send(kind, pos):
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    event = QMouseEvent(kind, pet.mapFromGlobal(pos).toPointF(), pos.toPointF(),
                        button, held, Qt.NoModifier)
    app.sendEvent(pet, event)


app = QApplication([])
assert app.platformName() == "windows"
pack = Path(sys.argv[1])
moves, clicks = [], []
pet = Probe(MotionPack(pack), entries=PoseEntries(pack/"index.json", pack/"pose-transitions.json"))
pet.setAttribute(Qt.WA_ShowWithoutActivating)
pet.move(160, 160)
pet.show()
try:
    wait(350)
    origin = pet.pos()
    anchor = origin + QPoint(128, 128)
    send(QEvent.MouseButtonPress, anchor)
    for i in range(180):
        delta = QPoint(24 + i, i // 3)
        pet.drag = perf_counter_ns()
        send(QEvent.MouseMove, anchor + delta)
        wait(16)
        assert pet.drag is None and (pet.pos() - origin - delta).manhattanLength() <= 2
    send(QEvent.MouseButtonRelease, anchor + delta)
    wait(2150)
    for i in range(24):
        pos = pet.pos() + QPoint(128, 128)
        send(QEvent.MouseButtonPress, pos)
        wait(40)
        pet.click = perf_counter_ns()
        send(QEvent.MouseButtonRelease, pos)
        wait(210)
        assert pet.click is None, (i, pet.action)
    data = {}
    for name, values in (("drag", moves), ("tap", clicks)):
        p95 = sorted(values)[ceil(len(values)*.95)-1]
        print(name, len(values), "P95 ms", p95)
        data[name] = dict(p95_ms=p95, samples_ms=values)
    Path(sys.argv[2]).write_text(json.dumps(data, indent=2), "utf8")
finally:
    pet.close()

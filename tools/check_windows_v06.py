"""Exercise wakeups while the Windows animation timer is paused."""
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet


def wait(ms):
    # Run the normal event loop so the Python decode worker can finish.
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def check(pet):
    pet.move(120, 140)
    pet.show()
    wait(200)
    pet.start_dock("right")
    wait(1450)
    assert pet.dock_phase == "rest"
    assert pet.edge_policy.due_at_ms is not None and pet.timer.remainingTime() > 5000
    pet.quota_ui.open()
    wait(150)
    assert pet.quota_ui.detail.isVisible() and not pet.timer.isActive()
    pet.quota_ui.detail.hide()
    wait(150)
    assert pet.timer.remainingTime() > 5000
    assert pet.preferences.save(replace(pet.preferences.options, random_peek=False))
    pet.controls.apply_options()
    wait(150)
    assert not pet.timer.isActive()
    pet.request_peek()
    wait(220)
    assert pet.dock_phase == "extend"
    wait(2700)
    assert pet.dock_phase == "rest" and not pet.timer.isActive()
    point = QPoint(125, 120)
    QTest.mousePress(pet, Qt.LeftButton, pos=point)
    wait(280)
    assert pet.dock is None and pet.action == "lift"
    QTest.mouseRelease(pet, Qt.LeftButton, pos=point)
    wait(140)
    assert pet.action == "land"
    pet.hide()
    assert not pet.timer.isActive()
    pet.show()
    wait(2200)
    assert pet.presented[0] == "idle" and pet.timer.isActive()
    print("PASS: rest, quota pause/resume, preference, manual peek, long press, land, hide/show")


if __name__ == "__main__":
    app = QApplication([])
    assert app.platformName() == "windows"
    with TemporaryDirectory() as folder:
        widget = Pet(MotionPack(sys.argv[1]), preferences=Preferences(Path(folder)/"settings.ini"))
        if widget.controls:
            widget.controls.fullscreen_timer.stop()
        try:
            check(widget)
        finally:
            widget.close()

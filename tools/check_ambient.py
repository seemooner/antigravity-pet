"""Exercise autonomous playback and user priority without moving the system cursor."""
from pathlib import Path
import sys
import time
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt, QEventLoop, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from idle_policy import IdlePolicy
from motion import MotionPack
from pet_v01 import Pet


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def boundary(pet, choose):
    pet.idle_policy = IdlePolicy(choose)
    pet.track_started = time.perf_counter() - pet.idle_policy.due * 4
    pet.update_frame()
    wait(90)


app = QApplication([])
app.setQuitOnLastWindowClosed(False)
pet = Pet(MotionPack(sys.argv[1]))
try:
    pet.show()
    wait(150)
    boundary(pet, min)
    assert pet.presented[0] == "blink"
    pet.start_quota()
    wait(100)
    assert pet.presented[0] == "quota"
    pet.machine.finish_playback(pet.machine.update().animation_id)
    wait(120)
    with patch("pet_v01.QCursor") as pointer:
        pointer.pos.return_value = pet.geometry().center() + QPoint(-300, 0)
        boundary(pet, max)
        assert pet.presented[0] == "gaze_left"
    pet.hide()
    pet.show()
    wait(150)
    assert pet.presented[0] == "idle"
    with patch("pet_v01.QCursor") as pointer:
        pointer.pos.return_value = pet.geometry().center()
        boundary(pet, max)
        assert pet.presented[0] == "ear_twitch"
    QTest.mousePress(pet, Qt.LeftButton, pos=QPoint(128, 128))
    wait(260)
    assert pet.presented[0] == "lift"
    QTest.mouseRelease(pet, Qt.LeftButton, pos=QPoint(128, 128))
    wait(100)
    assert pet.presented[0] == "land"
    print("PASS blink, manual star dial, gaze, hide/show, ear twitch, lift and land")
finally:
    pet.close()

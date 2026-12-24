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
from gesture_policy import GesturePolicy
from motion import MotionPack
from pet_v01 import Pet
from transitions import PoseEntries


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def boundary(pet, choose, activity="standard"):
    pet.idle_policy = IdlePolicy(choose, activity)
    pet.track_started = time.perf_counter() - pet.idle_policy.due * 4
    pet.update_frame()
    wait(90)


app = QApplication([])
app.setQuitOnLastWindowClosed(False)
folder = Path(sys.argv[1])
sidecar = folder / "pose-transitions.json"
entries = PoseEntries(folder / "index.json", sidecar) if sidecar.exists() else None
pet = Pet(MotionPack(folder), entries=entries)
try:
    pet.move(app.primaryScreen().availableGeometry().center() - QPoint(128, 128))
    pet.show()
    wait(150)
    assert pet.region_at(QPoint(0, 0)) is None
    QTest.mouseClick(pet, Qt.LeftButton, pos=QPoint(40, 40))
    assert pet.gesture is None and pet.companion.snapshot.total_interactions == 0
    boundary(pet, min)
    assert pet.presented[0] == "blink"
    pet.start_quota()
    wait(100)
    assert pet.presented[0] == "quota"
    pet.machine.finish_playback(pet.machine.update().animation_id)
    wait(120)
    with patch("pet_v01.QCursor") as pointer:
        for sign in (-1, 1):
            pointer.pos.return_value = pet.geometry().center() + QPoint(0, 180*sign)
            wait(280)
            assert all(sign*y > .6 for x,y in pet.pupils.offsets), pet.pupils.offsets
        for direction, offset in (("left", -160), ("right", 160)):
            pointer.pos.return_value = pet.geometry().center() + QPoint(offset, 0)
            wait(600)
            assert pet.presented[0] == "gaze_" + direction, pet.presented[:2]
            wait(1450)
            assert pet.action == "idle"
        assert pet.companion.snapshot.total_interactions == 1  # manual star dial only
        pointer.pos.return_value = pet.geometry().center() + QPoint(-200, 0)
        wait(700)
        assert pet.presented[0] == "gaze_left"
        active = pet.ambient_id
        pointer.pos.return_value = pet.geometry().center() + QPoint(200, 0)
        wait(750)
        assert pet.presented[0] == "gaze_right" and pet.ambient_id == active
        assert pet.companion.snapshot.total_interactions == 1
    pet.hide()
    assert not any(x or y for x,y in pet.pupils.offsets)
    pet.show()
    wait(150)
    assert pet.presented[0] == "idle"
    with patch("pet_v01.QCursor") as pointer:
        pointer.pos.return_value = pet.geometry().center()
        boundary(pet, max, "quiet")
        assert pet.presented[0] == "ear_twitch"
    QTest.mousePress(pet, Qt.LeftButton, pos=QPoint(128, 128))
    wait(260)
    assert pet.presented[0] == "lift"
    QTest.mouseRelease(pet, Qt.LeftButton, pos=QPoint(128, 128))
    wait(100)
    assert pet.presented[0] == "land"
    assert pet.mood.read() == "surprised"
    wait(2150)
    pet.ambient_enabled = False
    before = pet.companion.snapshot.total_interactions
    assert before == 1
    for size in (256, 320):
        pet.set_pet_size(size)
        for x, y, track, mood in ((125, 50, "ear_twitch", "curious"),
                                  (170, 99, "pat", "fond"),
                                  (155, 155, "happy", "happy"),
                                  (73, 173, "tail_glance", "curious")):
            pet.gesture_policy = GesturePolicy(clock=pet.now_ms)
            point = QPoint(round(x*size/320), round(y*size/320))
            QTest.mouseClick(pet, Qt.LeftButton, pos=point)
            wait(160)
            assert pet.action == track and pet.presented[0] == track, (size, track, pet.action)
            assert pet.mood.read() == mood
    assert pet.companion.snapshot.total_interactions == before + 8
    pet.gesture_policy = GesturePolicy(clock=pet.now_ms)
    for _ in range(3):
        QTest.mouseClick(pet, Qt.LeftButton, pos=QPoint(170, 99))
        wait(90)
    assert pet.action == "shy" and pet.mood.read() == "shy"
    assert pet.companion.snapshot.total_interactions == before + 11
    print("PASS blink, quota, both gaze directions, hide/show, lift/land, 4 regions x 2 sizes, shy combo")
finally:
    pet.close()

"""Play V1.6 actions end-to-end with isolated state, without system input."""
from pathlib import Path
import sys
import time

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet, INTERACTIONS
from motion import MotionPack
from transitions import PoseEntries


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def check(pet, size, folder):
    pet.set_pet_size(size)
    sheet = QImage(size*4, size, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(0xff40394f)
    rub = "stretch_rub" if "stretch_rub" in pet.pack.tracks else "rub"
    if rub == "stretch_rub":
        assert not {"rub", "stretch"}.intersection(pet.pack.tracks)
    for col, (track, mood) in enumerate((("desk", "sleepy"), (rub, "sleepy"),
                                         ("drink", "fond"), ("wave_both", "happy"))):
        assert track in INTERACTIONS
        manual = pet.companion.snapshot.interactions["manual"]
        duration = pet.pack.tracks[track].ends[-1]
        pet.start_interaction(track)
        start = time.monotonic()
        wait(200)
        assert pet.presented[0] == track and pet.mood.read() == mood, pet.presented[:2]
        if track == "stretch_rub":
            action_id = pet.machine.update().animation_id
            wait(1900)
            assert pet.presented[0] == track and 50 <= pet.presented[1] <= 82
            wait(2900)
            assert pet.machine.update().animation_id == action_id and pet.presented[1] >= 140
        else:
            wait(round(duration*.48)-200)
        assert pet.presented[0] == track and pet.presented[1] > 10
        painter = QPainter(sheet)
        painter.drawImage(size*col, 0, pet.grab().toImage())
        painter.end()
        wait(max(200, round(duration+260-(time.monotonic()-start)*1000)))
        assert pet.presented[0] == "idle", pet.presented[:2]
        assert pet.companion.snapshot.interactions["manual"] == manual+1
    assert sheet.save(str(folder/f"actions-{size}.png"))
    print("PASS", size, "all 4 actions, mood, manual count, return to idle", flush=True)


if __name__ == "__main__":
    app = QApplication([])
    base, folder = map(Path, sys.argv[1:3])
    folder.mkdir(exist_ok=True, parents=True)
    pet = Pet(MotionPack(base), entries=PoseEntries(base/"index.json", base/"pose-transitions.json"))
    pet.ambient_enabled = False
    try:
        pet.show()
        wait(250)
        for size in (256, 320):
            check(pet, size, folder)
        pet.start_interaction("desk", manual=False)
        pet.ambient_id = pet.machine.update().animation_id
        wait(1600)
        pet.start_interaction("wave_both")
        wait(120)
        assert pet.presented[0] == "wave_both" and pet.settle_y > 0
        wait(300)
        assert pet.settle_y == 0
        print("PASS desk interruption and settle")
    finally:
        pet.close()

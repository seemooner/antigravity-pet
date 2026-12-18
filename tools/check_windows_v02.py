"""Exercise all tracks in the native Qt window with scripted Qt input."""
import argparse
from pathlib import Path
import sys
from time import monotonic, sleep

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_v01 import INTERACTIONS, Pet
from transitions import PoseEntries


class CheckPet(Pet):
    def __init__(self, *args):
        super().__init__(*args)
        self.painted_tracks = set()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.presented:
            self.painted_tracks.add(self.presented[0])


def validate(pet, app):
    def until(predicate, timeout=8):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            app.processEvents()
            if predicate():
                return
            sleep(0.004)
        raise AssertionError(f"Timed out for {pet.action}; painted {sorted(pet.painted_tracks)}")

    def painted(track):
        until(lambda: pet.presented and pet.presented[0] == track)

    def click_badge(phase):
        assert pet.dock_phase == phase
        before = pet.quota_ui.badge.geometry()
        QTest.mouseClick(pet.quota_ui.badge, Qt.LeftButton)
        assert pet.quota_ui.detail.isVisible()
        assert pet.dock_phase == phase and pet.dock
        assert pet.quota_ui.badge.geometry() == before
        pet.quota_ui.detail.hide()

    painted("idle")
    for track in INTERACTIONS:
        pet.start_interaction(track)
        painted(track)
        painted("idle")
    QTest.keyClick(pet, Qt.Key_Space)
    painted("quota")
    mouse = QPoint(128, 135)
    QTest.mousePress(pet, Qt.LeftButton, pos=mouse)
    painted("lift")
    painted("hold")
    QTest.mouseRelease(pet, Qt.LeftButton, pos=mouse)
    painted("land")
    painted("idle")

    for side in ("left", "right"):
        pet.start_dock(side)
        painted(f"edge_enter_{side}")
        until(lambda: pet.dock_phase == "rest")
        click_badge("rest")
        pet.request_peek()
        painted(f"edge_peek_{side}")
        for phase in ("peek", "return"):
            until(lambda: pet.dock_phase == phase)
            click_badge(phase)
        until(lambda: pet.dock_phase == "rest")
        pet.clear_dock()
        painted("idle")

    expected = set(pet.pack.tracks)
    if expected != pet.painted_tracks:
        raise AssertionError(f"missing tracks {sorted(expected - pet.painted_tracks)}")
    print(f"Qt={app.platformName()} DPR={pet.devicePixelRatioF()} painted {len(expected)} tracks")
    print(", ".join(sorted(expected)))
    print("six scripted quota detail clicks kept docking and badge position")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    application = QApplication(sys.argv[:1])
    if application.platformName() != "windows":
        raise SystemExit("Use the native Windows Qt backend")
    poses = PoseEntries(args.pack / "index.json", args.pack / "pose-transitions.json")
    widget = CheckPet(MotionPack(args.pack), args.trace, poses)
    widget.move(application.primaryScreen().availableGeometry().center() - QPoint(128, 128))
    widget.show()
    try:
        validate(widget, application)
    finally:
        widget.close()

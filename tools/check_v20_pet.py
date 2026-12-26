"""Offscreen real-Pet verification for V2.0 P6 across all five costumes."""
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from action_state import Action, Phase
from motion import MotionPack
from pet_preferences import COSTUMES, Preferences
from pet_v01 import Pet
from star_controller import StarController
from wardrobe import STYLES, wear


def force_idle(pet):
    pet.machine._begin(Action.IDLE, Phase.IDLE, pet.machine._clock())
    pet.sync_action()

ASSETS = ROOT_DIR / "out" / "v184-final" / "package" / "AntigravityPet" / "assets"
OUT = ROOT_DIR / "out" / "v20"
OUT.mkdir(parents=True, exist_ok=True)


def step_frame(pet, dt_s=1 / 60):
    pet.life_last_ns = time.perf_counter_ns() - int(dt_s * 1e9)
    t0 = time.perf_counter()
    pet.update_frame()
    pet.repaint()
    return (time.perf_counter() - t0) * 1000.0


def main():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    for font in ("msyh", "msyhbd"):
        QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{font}.ttc")
    pack = MotionPack(ASSETS)

    timings = {}
    interrupt_stats = {}
    cell = 192
    rows = ("idle", "grab", "stretch_rub", "drink", "shy")
    sheet = QImage(len(COSTUMES) * cell, len(rows) * cell, QImage.Format_RGBA8888_Premultiplied)
    sheet.fill(QColor("#211e32"))
    sp = QPainter(sheet)
    sp.setRenderHint(QPainter.SmoothPixmapTransform)

    with TemporaryDirectory() as tmp:
        prefs = Preferences(Path(tmp) / "prefs.ini")
        prefs.save(replace(prefs.options, activity="standard", follow_cursor=True))
        pet = Pet(pack, preferences=prefs, companion_path=Path(tmp) / "companion.json")
        pet.controls.fullscreen_timer.stop()
        pet.ambient_enabled = False
        pet.stars = StarController(pet, True)
        pet.stars.area_override = QRect(0, 0, 1400, 900)
        pet.move(400, 200)
        pet.show()
        QTest.qWait(80)

        try:
            for col, key in enumerate(COSTUMES):
                assert wear(pet, key, True), key
                for size in (256, 320):
                    pet.set_pet_size(size)
                    for _ in range(2):
                        step_frame(pet)
                    samples = []
                    for action in ("idle", "wave_both", "stretch_rub", "drink", "shy"):
                        force_idle(pet)
                        if action != "idle":
                            aid = pet.start_interaction(action, manual=False)
                            assert aid is not None
                        for j in range(18):
                            if action != "idle":
                                dur_ms = pet.pack.tracks[action].ends[-1]
                                pet.machine._started = pet.machine._clock() - int(dur_ms * (j / 18.0))
                            samples.append(step_frame(pet))
                        if action != "idle":
                            pet.machine.finish_playback(pet.machine.update().animation_id)
                            pet.sync_action()
                    samples.sort()
                    med = round(samples[len(samples) // 2], 3)
                    p95 = round(samples[int(0.95 * len(samples))], 3)
                    mx = round(samples[-1], 3)
                    timings[f"{key}-{size}"] = {
                        "frames": len(samples),
                        "median_ms": med,
                        "p95_ms": p95,
                        "max_ms": mx,
                    }
                    assert med < 16.6, f"{key}-{size} median exceeded 16.6ms: {med}"
                    assert p95 < 33.3, f"{key}-{size} p95 exceeded 33.3ms: {p95}"

                # Contact sheet at 320px
                pet.set_pet_size(320)
                for row_idx, label in enumerate(rows):
                    if label == "idle":
                        pet.machine.finish_playback(pet.machine.update().animation_id)
                        pet.sync_action()
                        step_frame(pet)
                    elif label == "grab":
                        pet.machine.finish_playback(pet.machine.update().animation_id)
                        pet.sync_action()
                        gesture = pet.machine.press((400, 300))
                        pet.gesture = gesture
                        pet.machine.move(gesture, (480, 300))
                        pet.sync_action()
                        for _ in range(10):
                            step_frame(pet)
                        snap = pet.grab().toImage()
                        sp.drawImage(QRect(col * cell, row_idx * cell, cell, cell), snap)
                        pet.machine.release(gesture)
                        pet.gesture = None
                        pet.sync_action()
                        for _ in range(5):
                            step_frame(pet)
                        force_idle(pet)
                        continue
                    else:
                        force_idle(pet)
                        assert pet.start_interaction(label, manual=False) is not None
                        dur_ms = pet.pack.tracks[label].ends[-1]
                        pet.machine._started = pet.machine._clock() - int(dur_ms * 0.5)
                        step_frame(pet)
                    snap = pet.grab().toImage()
                    sp.drawImage(QRect(col * cell, row_idx * cell, cell, cell), snap)
                    pet.machine.finish_playback(pet.machine.update().animation_id)
                    pet.sync_action()

                # Mid-action grab wrist continuity inside real Pet for rigged costumes
                if key in STYLES:
                    stats = {}
                    for action, phase in (("stretch_rub", 0.34), ("drink", 0.51), ("wave_both", 0.38), ("shy", 0.47)):
                        force_idle(pet)
                        assert pet.start_interaction(action, manual=False) is not None
                        dur_ms = pet.pack.tracks[action].ends[-1]
                        pet.machine._started = pet.machine._clock() - int(dur_ms * phase)
                        step_frame(pet)
                        prev = [j[2] for j in pet.life.joints]
                        gesture = pet.machine.press((400, 300))
                        pet.gesture = gesture
                        pet.machine.move(gesture, (480, 300))
                        pet.sync_action()
                        peak = 0.0
                        for _ in range(30):
                            step_frame(pet)
                            cur = [j[2] for j in pet.life.joints]
                            for old, new in zip(prev, cur):
                                peak = max(peak, math.hypot((new - old).x(), (new - old).y()))
                            prev = cur
                        stats[f"{action}@{phase}"] = round(peak, 3)
                        assert peak < 12.0, f"{key} {action}@{phase} wrist jump {peak}"
                        pet.machine.release(gesture)
                        pet.gesture = None
                        pet.sync_action()
                    force_idle(pet)
                    interrupt_stats[key] = stats
        finally:
            sp.end()
            pet.close()

    assert sheet.save(str(OUT / "p6-pet-5costumes.png"))
    (OUT / "p6-timings.json").write_text(json.dumps(timings, indent=2), "utf8")
    (OUT / "p6-interrupt.json").write_text(json.dumps(interrupt_stats, indent=2), "utf8")
    print("p6-timings:", json.dumps(timings))
    print("p6-interrupt:", json.dumps(interrupt_stats))
    print("PASS real-Pet P6 five-costume check")


if __name__ == "__main__":
    main()

"""Short native Qt comparison. Uses demo data and a private profile."""
import argparse
import ctypes
import json
from math import ceil
from pathlib import Path
import sys
import time

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("pack", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--trace", action="store_true")
parser.add_argument("--playback-only", action="store_true")
args = parser.parse_args()


def process_cycles():
    count = ctypes.c_ulonglong()
    if not ctypes.windll.kernel32.QueryProcessCycleTime(ctypes.c_void_p(-1), ctypes.byref(count)):
        raise ctypes.WinError()
    return count.value
sys.path.insert(0, str(args.source.resolve()))
from motion import MotionPack
from pet_v01 import Pet
from pet_preferences import Preferences
from transitions import PoseEntries


class Probe(Pet):
    def update_frame(self):
        self.ticks += 1
        super().update_frame()

    def paintEvent(self, event):
        super().paintEvent(event)
        self.paints.append(time.perf_counter_ns())


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def sample(name, ms):
    pet.ticks = 0
    pet.paints = []
    cycles = process_cycles()
    cpu = time.process_time()
    start = time.perf_counter()
    wait(ms)
    duration = time.perf_counter() - start
    busy = time.process_time() - cpu
    cycles = process_cycles() - cycles
    stamps = pet.paints
    gaps = [round((b-a)/1e6, 3) for a, b in zip(stamps, stamps[1:])]
    row = dict(cycles=cycles, seconds=round(duration, 3), one_core_pct=round(100*busy/duration, 2),
               callbacks=pet.ticks, paints=len(stamps), track=pet.action,
               p95_ms=sorted(gaps)[ceil(.95*len(gaps))-1] if gaps else None)
    print(name, row, flush=True)
    results[name] = dict(row, intervals_ms=gaps)


app = QApplication([])
app.setQuitOnLastWindowClosed(False)
args.output.mkdir(parents=True, exist_ok=False)
poses = PoseEntries(args.pack / "index.json", args.pack / "pose-transitions.json")
pet = Probe(MotionPack(args.pack), args.output / "trace.jsonl" if args.trace else None,
            poses, preferences=Preferences(args.output / "settings.ini"))
if pet.controls:
    pet.controls.fullscreen_timer.stop()
pet.setAttribute(Qt.WA_ShowWithoutActivating)
pet.move(100, 120)
results = {}
try:
    pet.paints, pet.ticks = [], 0
    pet.show()
    wait(450)
    if not args.playback_only:
        sample("idle", 4000)
    pet.start_quota()
    wait(250)
    sample("quota", 4000)
    if args.playback_only:
        (args.output / "metrics.json").write_text(json.dumps(results, indent=2), "utf8")
        sys.exit(0)
    for _ in range(80):
        if pet.action == "idle":
            break
        wait(100)
    pet.start_dock("left")
    wait(1800)
    assert pet.dock_phase == "rest"
    sample("rest", 3200)
    pet.controls.toggle_visibility()
    wait(200)
    sample("hidden", 2200)
    pet.controls.reveal()
    wait(250)
    assert pet.isVisible() and pet.presented[0] == "idle"
    (args.output / "metrics.json").write_text(json.dumps(results, indent=2), "utf8")
finally:
    pet.close()

"""Run a bounded, isolated Windows Qt soak. No desktop, real CLI or user profile."""
import argparse
from collections import deque
import ctypes as c
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from statistics import median
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_LOGGING_RULES"] = "qt.qpa.*=false"
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from transitions import PoseEntries


class Counters(c.Structure):
    _fields_ = [("cb", c.c_uint32), ("faults", c.c_uint32)] + [
        (key, c.c_size_t) for key in ("peak_ws", "ws", "peak_paged", "paged",
        "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile", "private")]


def memory():
    process = c.c_void_p(-1)
    counters = Counters()
    counters.cb = c.sizeof(counters)
    handles = c.c_uint32()
    if not c.windll.psapi.GetProcessMemoryInfo(process, c.byref(counters), counters.cb):
        raise c.WinError()
    if not c.windll.kernel32.GetProcessHandleCount(process, c.byref(handles)):
        raise c.WinError()
    return dict(ws=round(counters.ws/2**20, 3), private=round(counters.private/2**20, 3),
                peak_ws=round(counters.peak_ws/2**20, 3), handles=handles.value)


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class Summary:
    """Retain only two fixed windows so instrumentation does not mimic a leak."""
    def __init__(self):
        self.first = []
        self.recent = deque(maxlen=30)
        self.idle_count = 0
        self.data = dict(samples=0, max_gap_s=0)

    def add(self, row):
        data = self.data
        previous = data.get("last", row)
        data["max_gap_s"] = max(data["max_gap_s"], row["elapsed"] - previous["elapsed"])
        data["samples"] += 1
        data["last"] = row
        if row["phase"] == "idle" and row["elapsed"] >= 300:
            self.idle_count += 1
            if len(self.first) < 30:
                self.first.append(row)
            self.recent.append(row)
            if self.idle_count >= 60:
                for key in ("ws", "private", "handles"):
                    data[key + "_median_delta"] = round(
                        median(r[key] for r in self.recent) - median(r[key] for r in self.first), 3)


def run(pet, folder, seconds):
    stats = Summary()
    start = time.perf_counter()
    pet.show()
    wait(500)
    assert pet.presented and pet.presented[0] == "idle"
    steps = [("quota", pet.start_quota, 3000), ("card", pet.quota_ui.open, 1000),
             ("card_closed", pet.quota_ui.detail.hide, 2000),
             ("dock", lambda: pet.start_dock("left"), 1400), ("peek", pet.request_peek, 1600),
             ("return", lambda: None, 1300), ("undock", pet.clear_dock, 500),
             ("hidden", pet.controls.toggle_visibility, 1200),
             ("idle", pet.controls.reveal, 3000)]
    cycle = 0
    while time.perf_counter()-start < seconds:
        cycle += 1
        for phase, action, ms in steps:
            action()
            wait(ms)
            row = dict(utc=datetime.now(timezone.utc).isoformat(), pid=os.getpid(),
                       elapsed=round(time.perf_counter()-start, 3), cycle=cycle, phase=phase,
                       track=pet.action, frames=pet.changed, **memory())
            with (folder/"samples.jsonl").open("a", encoding="utf8") as stream:
                print(json.dumps(row), file=stream)
            stats.add(row)
            if phase == "idle":
                assert pet.isVisible() and pet.presented[0] == "idle"
            if phase == "peek":
                assert pet.dock_phase == "peek"
            if row["elapsed"] >= seconds:
                break
        (folder/"progress.tmp").write_text(json.dumps(stats.data, indent=2), "utf8")
        (folder/"progress.tmp").replace(folder/"progress.json")
    (folder/"finished.json").write_text(json.dumps(stats.data, indent=2), "utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pack", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=28800)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=False, parents=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == "offscreen"
    poses = PoseEntries(args.pack/"index.json", args.pack/"pose-transitions.json")
    pet = Pet(MotionPack(args.pack), entries=poses, preferences=Preferences(args.output/"prefs.ini"))
    if pet.controls:
        pet.controls.fullscreen_timer.stop()
    try:
        run(pet, args.output, args.seconds)
    finally:
        pet.close()

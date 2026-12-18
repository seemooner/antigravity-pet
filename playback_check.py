"""Opt-in native playback check for the installed candidate, without user input."""
import json
from math import ceil
import time

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication

from diagnostics import VERSION


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def run(pet, path):
    app = QApplication.instance()
    app.setQuitOnLastWindowClosed(False)
    pet.setAttribute(Qt.WA_ShowWithoutActivating)
    pet.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    pet.show()
    results = []
    try:
        for screen in app.screens():
            pet.move(screen.availableGeometry().center() - pet.rect().center())
            wait(550)
            if pet.screen() != screen or pet.action != "idle":
                raise RuntimeError("Screen placement or idle state failed")
            pet.start_quota()
            wait(250)
            pet.paint_samples = []
            start = time.perf_counter_ns()
            wait(4000)
            seconds = (time.perf_counter_ns() - start) / 1e9
            stamps, pet.paint_samples = pet.paint_samples, None
            intervals = [round((b-a)/1e6, 3) for a,b in zip(stamps, stamps[1:])]
            if not intervals or pet.action != "quota":
                raise RuntimeError("No sustained star dial playback")
            results.append(dict(geometry=screen.geometry().getRect(), dpr=pet.devicePixelRatioF(),
                                seconds=seconds, paints=len(stamps), fps=len(stamps)/seconds,
                                p95_ms=sorted(intervals)[ceil(len(intervals)*.95)-1],
                                intervals_ms=intervals))
            wait(1350)
        path.write_text(json.dumps(dict(version=VERSION, backend=app.platformName(),
                                        screens=results), indent=2), "utf8")
    finally:
        pet.close()
    return 0

"""Opt-in native playback check for the installed candidate, without user input."""
import json
from math import ceil
import time

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication

from diagnostics import VERSION


def wait(ms):
    loop = QEventLoop()
    timer = QTimer(loop)
    timer.setTimerType(Qt.PreciseTimer)
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(ms)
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
            # Begin the timed interval only after a real on-screen quota frame.
            deadline = time.perf_counter() + .75
            while not (pet.presented and pet.presented[0] == "quota"):
                if time.perf_counter() >= deadline:
                    raise RuntimeError("Quota first frame timed out")
                wait(10)
            wait(100)
            pet.paint_samples = []
            start = time.perf_counter_ns()
            wait(4000)
            seconds = (time.perf_counter_ns() - start) / 1e9
            stamps, pet.paint_samples = pet.paint_samples, None
            intervals = [round((b-a)/1e6, 3) for a,b in zip(stamps, stamps[1:])]
            if not intervals:
                raise RuntimeError("Quota frames stopped painting")
            if pet.action != "quota":
                raise RuntimeError("Quota playback interrupted")
            results.append(dict(geometry=screen.geometry().getRect(), dpr=pet.devicePixelRatioF(),
                                seconds=seconds, paints=len(stamps), fps=len(stamps)/seconds,
                                p95_ms=sorted(intervals)[ceil(len(intervals)*.95)-1],
                                intervals_ms=intervals))
            wait(1350)
        path.write_text(json.dumps(dict(version=VERSION, backend=app.platformName(),
                                        screens=results), indent=2), "utf8")
    except Exception as exc:
        path.with_suffix(".failure.json").write_text(json.dumps(dict(
            version=VERSION, error=str(exc), costume=pet.costume, action=pet.action,
            presented=pet.presented[:2] if pet.presented else None,
            visible=pet.isVisible(), minimized=pet.isMinimized(),
            dpr=pet.devicePixelRatioF(), completed_screens=len(results))), "utf8")
        raise
    finally:
        pet.close()
    return 0

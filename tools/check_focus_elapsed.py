"""Run an offscreen 15+5 minute acceptance sequence with the production timer."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMenu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet


def log(event, **fields):
    with report.open("a", encoding="utf8") as f:
        print(json.dumps(dict(at=datetime.now().astimezone().isoformat(), event=event,
                              **fields), ensure_ascii=False), file=f, flush=True)


def run_round(pet, kind, minutes, track):
    session = pet.controls.focus_session
    menu = QMenu()
    pet.populate_menu(menu)
    parent = next(a for a in menu.actions() if a.text() == "专注陪伴")
    action = next(a for a in parent.menu().actions() if a.text() == f"{kind} {minutes} 分钟")
    started = monotonic()
    action.trigger()
    assert session.alarm.isActive() and session.state.kind == kind
    log("started", kind=kind, minutes=minutes, remaining=session.state.remaining())
    loop = QEventLoop()
    check = QTimer()
    check.setInterval(250)
    def sample():
        if not session.state.kind or monotonic() - started > minutes * 60 + 10:
            loop.quit()
    check.timeout.connect(sample)
    check.start()
    loop.exec()
    check.stop()
    elapsed = monotonic() - started
    log("ended", kind=kind, elapsed=elapsed, action=pet.action, rounds=session.state.completed)
    assert minutes*60 <= elapsed <= minutes*60 + 5
    assert session.state.last == kind and session.state.completed == 1 and pet.action == track
    assert not session.alarm.isActive()
    QTimer.singleShot(9000, loop.quit)
    loop.exec()
    assert pet.action == "idle"


def run_pair(pet):
    session = pet.controls.focus_session
    menu = QMenu()
    pet.populate_menu(menu)
    parent = next(a for a in menu.actions() if a.text() == "专注陪伴")
    action = next(a for a in parent.menu().actions() if a.text() == "专注 25 分钟 + 休息 5 分钟")
    started = monotonic()
    action.trigger()
    state = session.state
    assert state.paired and session.alarm.isActive()
    log("started", kind=state.kind, remaining=state.remaining())
    loop = QEventLoop()
    for seconds, expected, track in ((1500, "休息", "stretch_rub"), (1800, None, "wave_both")):
        while state.kind != expected and monotonic() - started < seconds + 6:
            QTimer.singleShot(200, loop.quit)
            loop.exec()
        elapsed = monotonic() - started
        log("transition", elapsed=elapsed, action=pet.action, kind=state.kind,
            rounds=state.completed, minutes=state.focus_minutes)
        assert seconds <= elapsed <= seconds + 5 and state.kind == expected
        assert state.completed == 1 and state.focus_minutes == 25 and pet.action == track
        assert session.alarm.isActive() == bool(expected)
        QTimer.singleShot(9000, loop.quit)
        loop.exec()
        assert pet.action == "idle"


if __name__ == "__main__":
    report = Path(sys.argv[2]).resolve()
    report.touch(exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory() as tmp:
        pet = Pet(MotionPack(sys.argv[1]), preferences=Preferences(Path(tmp)/"settings.ini"))
        pet.controls.fullscreen_timer.stop()
        pet.ambient_enabled = False
        try:
            pet.show()
            before = pet.companion.snapshot.total_interactions
            if "--paired" in sys.argv:
                run_pair(pet)
            else:
                run_round(pet, "专注", 15, "stretch_rub")
                run_round(pet, "休息", 5, "wave_both")
            assert pet.companion.snapshot.total_interactions == before
            log("passed")
        except Exception as exc:
            log("failed", reason=type(exc).__name__)
            raise
        finally:
            pet.close()

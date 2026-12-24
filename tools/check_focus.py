"""Exercise the V1.7 menu and a real Qt timeout without desktop input."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication, QMenu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from companion_personal import Names
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def item(menu, text):
    return next(a for a in menu.actions() if a.text() == text and a.isVisible())


def submenu(pet, root, tray):
    root.clear()
    pet.populate_menu(root, from_tray=tray)
    root.focus_action = item(root, "专注陪伴")
    return root.focus_action.menu()


def expire(session):
    session.state.deadline = monotonic() + .04
    session.schedule()
    wait(170)
    assert not session.alarm.isActive() and not session.state.kind


app = QApplication([])
app.setQuitOnLastWindowClosed(False)
with TemporaryDirectory() as tmp:
    pet = Pet(MotionPack(sys.argv[1]), preferences=Preferences(Path(tmp)/"settings.ini"))
    pet.controls.fullscreen_timer.stop()
    pet.ambient_enabled = False
    session = pet.controls.focus_session
    menu = QMenu()
    try:
        pet.show()
        wait(150)
        before = pet.companion.snapshot.total_interactions
        assert not session.alarm.isActive()
        pet.controls.menu = menu
        for _ in range(40):
            pet.controls.refresh_menu()
        wait(50)
        children = menu.findChildren(QMenu, options=Qt.FindDirectChildrenOnly)
        assert len(children) == 3, len(children)
        print("PASS 40 tray rebuilds, three live submenus")
        sub = submenu(pet, menu, False)
        item(sub, "专注 25 分钟").trigger()
        assert session.alarm.isActive()
        pet.ambient_enabled = True
        with patch.object(pet, "follow_pointer", return_value=None) as follow:
            pet.update_frame()
            follow.assert_not_called()
        sub = submenu(pet, menu, True)
        item(sub, "暂停").trigger()
        assert not session.alarm.isActive() and session.state.held > 1490
        with patch.object(pet, "follow_pointer", return_value=None) as follow:
            pet.update_frame()
            follow.assert_called_once()
        pet.ambient_enabled = False
        item(submenu(pet, menu, False), "继续").trigger()
        assert session.alarm.isActive()
        pet.personal.names = Names(owner="小白", bubbles=True)
        pet.ambient_id = pet.start_interaction("blink", manual=False)
        expire(session)
        assert session.state.completed == 1
        assert pet.action in ("stretch_rub", "stretch"), pet.action
        if pet.action == "stretch_rub":
            assert pet.mood.stretch_at > pet.now_ms()
        assert pet.reaction_bubble.isVisible() and "小白" in pet.reaction_bubble.text()
        pet.dismiss_reaction()
        pet.interrupt_ambient()
        wait(100)
        item(submenu(pet, menu, True), "休息 5 分钟").trigger()
        expire(session)
        assert session.state.completed == 1 and pet.action in ("wave_both", "wave")
        pet.dismiss_reaction()
        pet.interrupt_ambient()
        wait(100)
        for reason in ("quiet", "hidden", "fullscreen", "manual"):
            pet.idle_policy.set_activity("quiet" if reason == "quiet" else "standard")
            pet.controls.fullscreen_controller.yielded = reason == "fullscreen"
            if reason == "hidden":
                pet.hide()
            if reason == "manual":
                pet.start_interaction("pat")
            item(submenu(pet, menu, True), "专注 15 分钟").trigger()
            expire(session)
            assert not pet.reaction_bubble.isVisible(), reason
            assert pet.action == ("pat" if reason == "manual" else "idle"), (reason, pet.action)
            if reason == "hidden":
                assert not pet.isVisible()
                pet.show()
        assert session.state.completed == 5
        assert pet.companion.snapshot.total_interactions == before + 1
        item(submenu(pet, menu, False), "专注 45 分钟").trigger()
        item(submenu(pet, menu, False), "结束本轮").trigger()
        assert not session.alarm.isActive() and session.state.completed == 5
        item(submenu(pet, menu, True), "专注 25 分钟 + 休息 5 分钟").trigger()
        assert session.state.paired
        session.state.deadline = monotonic() + .04
        session.schedule()
        wait(170)
        assert session.state.kind == "休息" and session.alarm.isActive()
        assert 298 < session.state.remaining() <= 300
        assert session.state.completed == 6 and session.state.focus_minutes == 110
        expire(session)
        assert session.state.completed == 6 and not session.state.kind
        print("PASS paired focus and break with exactly one completed round")
        item(submenu(pet, menu, True), "专注 25 分钟").trigger()
        print("PASS focus, pause, resume, stretch, break, wave, quiet, hidden, fullscreen, manual and cancel")
    finally:
        pet.close()
        assert not session.alarm.isActive()

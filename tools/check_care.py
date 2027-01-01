"""Exercise care settings and reminders offline with a controlled local clock."""
from pathlib import Path
from datetime import datetime
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QMenu
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences


def select(label):
    menu = QMenu()
    pet.populate_menu(menu)
    group = next(a for a in menu.actions() if a.text() == "互动与陪伴").menu()
    parent = next(a for a in group.actions() if a.text() == "作息与关怀")
    next(a for a in parent.menu().actions() if a.text() == label).trigger()


app = QApplication([])
app.setQuitOnLastWindowClosed(False)
with TemporaryDirectory() as tmp, patch("care.datetime") as wall, patch("care.system_busy",return_value=False) as busy:
    wall.now.return_value = datetime(2026,12,20,8)
    prefs = Path(tmp)/"prefs.ini"
    for restart in (False, True):
        pet = Pet(MotionPack(sys.argv[1]), preferences=Preferences(prefs))
        pet.controls.fullscreen_timer.stop()
        pet.controls._fullscreen_probe = lambda hwnd: False
        care = pet.controls.care
        try:
            pet.show()
            app.processEvents()
            before = pet.companion.snapshot.total_interactions
            if not restart:
                assert not care.timer.isActive()
                select("开启分时问候")
                select("每 30 分钟")
            assert care.timer.isActive()
            care.plan.next_allowed = 0
            care.poll()
            if not restart:
                assert "早上好" in pet.reaction_bubble.text()
                continue
            assert pet.reaction_bubble is None
            care.plan.active = 1800
            busy.return_value = True
            care.poll()
            assert pet.reaction_bubble is None
            busy.return_value = False
            pet.controls._fullscreen_probe = lambda hwnd: True
            care.poll()
            assert pet.reaction_bubble is None
            pet.controls._fullscreen_probe = lambda hwnd: False
            pet.controls.focus_session.command(pet.controls.focus_session.state.start,"专注",25)
            care.poll()
            assert pet.reaction_bubble is None
            pet.controls.focus_session.command(pet.controls.focus_session.state.cancel)
            care.poll()
            assert pet.reaction_bubble is None
            care.plan.next_allowed = 0
            care.poll()
            assert "喝口水" in pet.reaction_bubble.text()
            pet.dismiss_reaction()
            select("关怀静音 1 小时")
            care.plan.active = 1800
            care.plan.next_allowed = 0
            care.poll()
            assert not pet.reaction_bubble.isVisible()
            select("恢复关怀提醒")
            select("关闭分时问候")
            select("关闭提醒")
            assert not care.timer.isActive()
            assert pet.companion.snapshot.total_interactions == before
        finally:
            pet.close()
    print("PASS opt-in, restart, busy, full screen, focus, grace, water, mute, disable and accounting")

import sys, os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QMenu
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences
from book_dialog import BookDialog
from memory_book import empty

app = QApplication([])
app.setQuitOnLastWindowClosed(False)
for font in ("msyh.ttc", "msyhbd.ttc"):
    QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/font))
with TemporaryDirectory() as tmp, patch("care.system_busy", return_value=False), patch("care.datetime") as wall:
    wall.now.return_value = datetime(2026,12,20,16)
    prefs = Path(tmp)/"settings.ini"
    for restart in (False, True):
        pet = Pet(MotionPack(sys.argv[1]), preferences=Preferences(prefs))
        pet.preferences.save(replace(pet.preferences.options, theme=sys.argv[3] if len(sys.argv)>3 else "dark"))
        pet.controls.fullscreen_timer.stop()
        pet.controls._fullscreen_probe = lambda hwnd: False
        pet.ambient_enabled = False
        try:
            pet.show()
            app.processEvents()
            care = pet.controls.care
            menu = QMenu()
            pet.populate_menu(menu)
            group = next(a for a in menu.actions() if a.text() == "互动与陪伴").menu()
            assert "记忆与日记" in [a.text() for a in group.actions()]
            dialog = BookDialog(pet)
            dialog.show()
            app.processEvents()
            if not restart:
                assert not pet.book.path.exists()
                for box in dialog.checks.values():
                    box.setChecked(True)
                dialog.favorite.setCurrentIndex(dialog.favorite.findData("drink"))
                dialog.day.setText("12-20")
                care.next_invite = 0
                dialog.commit()
                assert care.next_invite > care.plan.clock() + 5390
                assert care.timer.isActive()
                pet.record_companion("chat", track="pat", cue="comfort")
                assert pet.mood.read() == "fond"
                continue
            assert pet.mood.read() == "fond"
            assert "闲聊 1" in dialog.rows.item(0).text()
            assert dialog.grab().save(sys.argv[2])
            dialog.reject()
            before = pet.companion.snapshot.total_interactions
            care.plan.next_allowed = care.next_invite = 0
            pet.book.last_contact -= 601
            pet.controls.fullscreen_controller.yielded = True
            care.poll()
            assert pet.reaction_bubble is None
            pet.controls.fullscreen_controller.yielded = False
            care.poll()
            assert pet.reaction_bubble is None
            care.plan.next_allowed = 0
            care.poll()
            assert pet.action == "wave_both" and "特别日子" in pet.reaction_bubble.text()
            assert pet.companion.snapshot.total_interactions == before
            assert care.next_invite > care.plan.clock() + 5390
            dialog.open_current()
            dialog.clear_book()
            dialog._confirm.cancel_btn.click()
            assert pet.book.data["days"]
            dialog.clear_book()
            dialog._confirm.confirm_btn.click()
            assert pet.book.data == empty() and not care.timer.isActive()
        finally:
            pet.close()
print("PASS menu, preferences, restart, mood, diary, full screen, grace, invitation, points, decline and clear")

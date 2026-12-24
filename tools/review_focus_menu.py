"""Capture actual Qt menus and validate their live text and bounds offscreen."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QMenu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences


def capture(pet, target, theme, stage):
    root = QMenu()
    pet.populate_menu(root)
    parent = next(a for a in root.actions() if a.text() == "专注陪伴")
    sub = parent.menu()
    sub.popup(QPoint(80, 80))
    app.processEvents()
    items = [a for a in sub.actions() if a.isVisible() and not a.isSeparator()]
    for a in items:
        missing = {c for c in a.text() if not c.isspace() and not sub.fontMetrics().inFontUcs4(ord(c))}
        assert not missing, (sub.fontInfo().family(), a.text(), missing)
        rect = sub.actionGeometry(a)
        assert sub.rect().contains(rect) and rect.height() > 0, a.text()
        assert sub.fontMetrics().horizontalAdvance(a.text()) <= rect.width() - 10, a.text()
    assert len(items) == (7 if stage == "idle" else 4)
    assert sub.grab().save(str(target/f"{theme}-{stage}.png"))
    sub.hide()
    app.processEvents()
    return items[2].text()


app = QApplication([])
if sys.platform == "win32":
    for filename in ("msyh.ttc", "msyhbd.ttc"):
        path = Path(os.environ["WINDIR"]) / "Fonts" / filename
        if QFontDatabase.addApplicationFont(str(path)) == -1:
            raise RuntimeError(f"Could not load {path} for offscreen review")
app.setQuitOnLastWindowClosed(False)
target = Path(sys.argv[2])
target.mkdir(exist_ok=True, parents=True)
with TemporaryDirectory() as tmp:
    prefs = Preferences(Path(tmp)/"settings.ini")
    pet = Pet(MotionPack(sys.argv[1]), preferences=prefs)
    pet.controls.fullscreen_timer.stop()
    try:
        session = pet.controls.focus_session
        for theme in ("dark", "light"):
            prefs.save(replace(prefs.options, theme=theme))
            assert capture(pet, target, theme, "idle") == "专注 15 分钟"
            session.command(session.state.start, "专注", 25, True)
            assert capture(pet, target, theme, "running") == "暂停"
            session.command(session.state.toggle)
            assert capture(pet, target, theme, "paused") == "继续"
            session.command(session.state.cancel)
        print("PASS two themes, three menu states, text and bounds")
    finally:
        pet.close()

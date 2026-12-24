"""Offscreen interaction and actual QWidget captures with isolated preferences."""
from pathlib import Path
from dataclasses import replace
import sys
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QImage, QPainter
from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences
from star_controller import StarController

app=QApplication([])
app.setQuitOnLastWindowClosed(False)
for font in ("msyh","msyhbd"):
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+font+".ttc")
with TemporaryDirectory() as tmp:
    p=Pet(MotionPack(sys.argv[1]), preferences=Preferences(Path(tmp)/"prefs.ini"))
    p.controls.fullscreen_timer.stop()
    p.ambient_enabled=False
    p.set_pet_size(320)
    p.stars=s=StarController(p,True)
    s.area_override=QRect(0,0,1400,900)
    p.move(1000,150)
    p.show()
    QTest.qWait(120)
    from wardrobe import Wardrobe, COSTUMES, wear
    from costume_motion import RIGGED, draw
    from wardrobe import STYLES
    out = Path(sys.argv[2]) if len(sys.argv)>2 else Path("out/v190-review")
    out.mkdir(parents=True, exist_ok=True)
    dialog = Wardrobe(p)
    dialog.show()
    for i,key in enumerate(COSTUMES):
        dialog.group.button(i).click()
        QTest.qWait(350)
        assert p.costume == key and p.presented, key
        assert not p.presented[2].isNull()
        p.grab().save(str(out/f"{key}.png"))
        if key != "original":
            n,j = p.presented[:2]
            assert n == "idle"
            assert p.presented[2] == draw(None,1,n,j/(len(p.pack.tracks[n].frames)-1),STYLES[key],(0.,0.))
            for track in RIGGED:
                assert all(tuple(f[2:6])==(0,0,320,320) for f in p.pack.tracks[track].frames)
    dialog.grab().save(str(out/"wardrobe.png"))
    assert p.start_interaction("stretch_rub", manual=False) is not None
    for i in (0,1,2,4):
        dialog.preview(i)
        assert p.frame and p.frame[0] == "stretch_rub" and not p.frame[2].isNull()
        assert p.costume_start is not None
        QTest.qWait(220)
        assert p.costume_start is None
        n,j = p.presented[:2]
        assert n == "stretch_rub" and p.presented[2] == draw(
            None,1,n,j/(len(p.pack.tracks[n].frames)-1),STYLES[p.costume])
    QTest.qWait(p.pack.tracks["stretch_rub"].ends[-1]+300)
    assert p.presented[0] == "idle"
    dialog.reject()
    assert p.costume == "original"
    dialog = Wardrobe(p)
    dialog.preview(2)
    dialog.commit()
    path = p.preferences.path
    p.close()
    p = Pet(MotionPack(sys.argv[1]), preferences=Preferences(path))
    assert p.costume == "volt" and p.costume_accent
    dialog = Wardrobe(p)
    dialog.match.setChecked(False)
    assert p.costume_accent is None
    dialog.reject()
    assert p.costume_accent
    from PySide6.QtWidgets import QMenu
    parent = QMenu()
    p.controls.appearance_menu(parent)
    menu = parent.findChildren(QMenu)[0]
    next(a for a in menu.actions() if a.text()=="恢复默认外观").trigger()
    assert p.costume == "original" and p.preferences.options.theme == "dark"
    assert p.width() == 256 and p.preferences.options.show_capsule
    assert Preferences(path).options.costume == "original"
    p.close()
    print("PASS: five costumes, R5, cancel, match, restart, reset")


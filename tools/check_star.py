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
    pill,q,t=s.windows.values()
    assert pill.isVisible() and not q.isVisible()
    def click(w,name):
        QTest.mouseClick(w.buttons[name][0],Qt.LeftButton)
        QTest.qWait(30)
    click(pill,"额度")
    assert t.isVisible() and not q.isVisible()
    click(t,"星盘明细")
    assert q.isVisible() and q.detail and not t.isVisible()
    click(q,"返回")
    assert t.isVisible() and not q.isVisible()
    click(t,"刷新")
    assert s.today()==128000
    for x,y in [(0,0),(1080,0),(0,580),(1080,580),(1000,150)]:
        p.move(x,y)
        QTest.qWait(40)
        assert all(w.isVisible() and s.area_override.contains(w.geometry()) and
                   not w.geometry().intersects(p.geometry()) for w in (pill,t))
    QTest.keyClick(t,Qt.Key_Escape)
    assert not s.order
    s.area_override=None
    # Qt offscreen emulates an 800 px desktop (533 logical pixels at 150%).
    for side in ("left","right"):
        p.start_dock(side)
        assert p.dock and p.dock.side==side
        QTest.qWait(300)
        assert pill.width()==54 and not t.isVisible() and p.dock_phase=="rest"
        assert pill.grab().save(sys.argv[2]+"/"+side+sys.argv[3]+".png")
        click(pill,"额度")
        assert not p.dock
        if p.screen().availableGeometry().width()<620:
            assert s.token.isVisible() and not t.isVisible()
            s.token.hide()
            p.clear_dock()
            print("compact fallback", p.screen().availableGeometry())
            continue
        assert pill.isVisible() and t.isVisible() and not s.quota.badge.isVisible()
        assert not t.geometry().intersects(p.geometry())
        assert p.screen().availableGeometry().contains(t.geometry())
        p.clear_dock()
    s.collapse()
    p.set_pet_size(320)
    s.area_override=QRect(0,0,1400,900)
    p.move(1000,150)
    p.start_quota()
    QTest.qWait(2300)
    p.controls.open_tokens()
    QTest.qWait(300)
    assert not q.isVisible() and t.isVisible()
    for theme in ("dark","light"):
        p.preferences.save(replace(p.preferences.options,theme=theme,pet_size=320))
        p.controls.apply_options()
        QTest.qWait(240)
        r=p.geometry()
        for w in (pill,t):
            r=r.united(w.geometry())
        r=r.adjusted(-24,-24,24,24)
        img=QImage(r.size(),QImage.Format_RGB32)
        img.fill(0x667692)
        painter=QPainter(img)
        bg=QImage("C:/Windows/Web/Wallpaper/Matebook/wallpaper_01.png")
        if not bg.isNull():
            painter.drawImage(img.rect(),bg.scaled(img.size(),Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation))
        painter.translate(-r.topLeft())
        for w in (p,pill,t):
            painter.drawImage(w.geometry(),w.grab().toImage())
        painter.end()
        assert img.save(sys.argv[2]+"/"+theme+sys.argv[3]+".png")
    click(t,"每日明细")
    click(t,"明细输出")
    assert s.token.metric_box.currentIndex()==1
    QTest.keyClick(t,Qt.Key_Escape)
    assert not t.detail
    assert not q.detail
    s.token.span.setCurrentIndex(2)
    click(t,"每日明细")
    assert t.page_count()==5
    if t.page_count()>1:
        click(t,"下一页")
        assert t.page==1
        click(t,"上一页")
        assert t.page==0
    click(t,"完整明细")
    assert s.token.isVisible()
    s.token.hide()
    p.quota_ui.open()
    click(t,"星盘明细")
    click(q,"完整明细")
    assert s.quota.detail.isVisible()
    s.quota.detail.hide()
    p.set_pet_size(256)
    QTest.qWait(60)
    assert not pill.geometry().intersects(p.geometry())
    p.hide()
    assert not pill.isVisible()
    p.close()
    print("PASS",sys.argv[3])

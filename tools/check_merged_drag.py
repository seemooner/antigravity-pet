"""Exercise the production quota presenter using deterministic offline data."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from dataclasses import replace
import sys
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences
from star_controller import StarController
from quota_contract import Bucket
from PySide6.QtCore import QProcess,QPointF
from time import monotonic
import ctypes
user=ctypes.windll.user32
user.WindowFromPoint.restype=ctypes.c_void_p
user.WindowFromPoint.argtypes=[ctypes.c_longlong]
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
with TemporaryDirectory() as tmp:
    prefs=Preferences(Path(tmp)/"prefs.ini")
    p=Pet(MotionPack(sys.argv[1]),preferences=prefs,live_quota=True,history_path=Path(tmp)/"history.json")
    p.controls.fullscreen_timer.stop()
    p.ambient_enabled=False
    p.stars=s=StarController(p)
    p.move(1100,400)
    p.show()
    try:
        QTest.qWait(500)
        s.both()
        s.token.span.setCurrentIndex(2)
        s.metric(1)
        q,t=s.windows[1],s.windows[2]
        t.show_detail()
        from PySide6.QtCore import QEventLoop,QTimer
        wait=QEventLoop()
        s.token.result.ready.connect(wait.quit)
        QTimer.singleShot(30000,wait.quit)
        wait.exec()
        t.turn(1)
        assert t.page==1
        completed=0
        origin=p.screen()
        other=next((sc for sc in app.screens() if sc.devicePixelRatio()!=origin.devicePixelRatio()),None)
        targets=[other,origin] if other else []
        for sc in targets:
            base=sc.geometry().topLeft()
            dest=base+(sc.availableGeometry().center()-base)*sc.devicePixelRatio()
            tx,ty,scale=dest.x(),dest.y(),sc.devicePixelRatio()
            r=p.geometry()
            pos=r.center()
            screen=p.screen()
            base=screen.geometry().topLeft()
            point=base+(pos-base)*screen.devicePixelRatio()
            x,y=point.x(),point.y()
            print("start",x,y,r,screen.devicePixelRatio(),flush=True)
            if not p.region_at(QPointF(pos-r.topLeft())) or user.WindowFromPoint((y<<32)+x)!=int(p.winId()):
                print("unsafe target")
                break
            proc=QProcess()
            proc.start("cmd.exe",["/c","agent-desktop.cmd","drag","--headed","--from-xy",f"{x},{y}","--to-xy",f"{tx},{ty}","--duration","900"])
            while proc.state()!=QProcess.NotRunning:
                QTest.qWait(30)
            QTest.qWait(800)
            screen=p.screen()
            area=screen.availableGeometry()
            seen=[p.geometry()]
            ok=screen.devicePixelRatio()==scale and not p.gesture
            for w in (s.windows[0],t):
                ok=ok and w.isVisible() and w.screen()==screen and area.contains(w.geometry()) and not any(w.geometry().intersects(a) for a in seen)
                seen.append(w.geometry())
            ok=ok and not q.isVisible() and t.detail and t.page==1 and s.token.metric_box.currentIndex()==1 and proc.exitCode()==0
            completed+=int(ok)
            print("drag",proc.exitCode(),screen.devicePixelRatio(),ok,[a.getRect() for a in seen],flush=True)
            if not ok:
                break
        assert completed==len(targets)
        s.collapse()
        QTest.qWait(500)
        for _ in range(80):
            if p.action=="idle": break
            QTest.qWait(50)
        pos=p.geometry().center()*p.screen().devicePixelRatio()
        x,y=pos.x(),pos.y()
        assert user.WindowFromPoint((y<<32)+x)==int(p.winId())
        proc=QProcess()
        proc.start("cmd.exe",["/c","agent-desktop.cmd","drag","--headed","--from-xy",f"{x},{y}","--to-xy","2,650","--duration","850"])
        while proc.state()!=QProcess.NotRunning:
            QTest.qWait(30)
        QTest.qWait(350)
        pill=s.windows[0]
        print("dock",p.action,p.dock_phase,pill.geometry(),p.geometry())
        assert p.dock_phase=="rest" and pill.width()==54 and not t.isVisible()
        base=p.screen().geometry().topLeft()
        point=base+(pill.geometry().center()-base)*p.screen().devicePixelRatio()
        x,y=point.x(),point.y()
        assert user.WindowFromPoint((y<<32)+x)==int(pill.winId())
        proc=QProcess()
        proc.start("cmd.exe",["/c","agent-desktop.cmd","drag","--headed","--from-xy",f"{x},{y}","--to-xy","1300,660","--duration","700"])
        while proc.state()!=QProcess.NotRunning:
            QTest.qWait(30)
        QTest.qWait(500)
        assert not p.dock and pill.width()==236 and not t.isVisible() and p.x()>500
        print("PASS edge drag",p.geometry())
    finally:
        p.close()


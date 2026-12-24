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
        q.show_detail()
        t.show_detail()
        from PySide6.QtCore import QEventLoop,QTimer
        wait=QEventLoop()
        s.token.result.ready.connect(wait.quit)
        QTimer.singleShot(30000,wait.quit)
        wait.exec()
        t.turn(1)
        assert t.page==1
        completed=0
        for tx,ty,scale in ([] if "--data" in sys.argv else [(4200,650,1.25),(1750,740,1.5)]):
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
            for w in s.windows.values():
                ok=ok and w.isVisible() and w.screen()==screen and area.contains(w.geometry()) and not any(w.geometry().intersects(a) for a in seen)
                seen.append(w.geometry())
            ok=ok and q.detail and t.detail and t.page==1 and s.token.metric_box.currentIndex()==1 and proc.exitCode()==0
            completed+=int(ok)
            print("drag",proc.exitCode(),screen.devicePixelRatio(),ok,[a.getRect() for a in seen],flush=True)
            if not ok:
                break
        assert completed==2
        from PySide6.QtCore import QTimer,QEventLoop,QThreadPool
        loop=QEventLoop()
        timer=QTimer()
        timer.timeout.connect(lambda:loop.quit() if s.token.refresh.isEnabled() and not p.quota_client.busy else None)
        timer.start(500)
        QTimer.singleShot(180000,loop.quit)
        loop.exec()
        timer.stop()
        QThreadPool.globalInstance().waitForDone()
        app.processEvents()
        data=s.token.data or {}
        if "--details" in sys.argv:
            s.token.span.setCurrentIndex(2)
            s.both() if not s.order else None
            q,t=s.windows[1],s.windows[2]
            q.show_detail()
            t.show_detail()
            assert q.detail_rows() and len(t.detail_rows())==30 and data.get("read")
            for key in range(4):
                s.metric(key)
                for page in range(5):
                    t.turn(page-t.page)
                    assert t.page==page and not t.grab().isNull()
            assert not q.grab().isNull()
            q.show_detail(False)
            t.show_detail(False)
            assert s.token.span.currentData()==30 and s.token.metric_box.currentIndex()==3
            print("PASS live details, 4 metrics, 5 pages, return")
        print("quota",p.quota_client.state.status,s.fraction() is not None,s.quota.badge.text(),s.quota.freshness_badge.text())
        print("token",data.get("read"),data.get("files"),data.get("failed"),s.today() is not None, s.token.status.text())
        for w in s.windows.values():
            assert not w.grab().isNull()
    finally:
        p.close()



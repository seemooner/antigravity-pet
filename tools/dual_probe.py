import sys,json,ctypes as c
from pathlib import Path
from ctypes.wintypes import RECT,POINT
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, Qt, QPoint
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from transitions import PoseEntries
app=QApplication([])
base=Path(sys.argv[2]) if len(sys.argv)>2 else Path("out/v090/install/installed/0.9.0-local/assets")
if len(app.screens()) < 2 or len({s.devicePixelRatio() for s in app.screens()}) < 2:
    raise SystemExit("Mixed DPI probe requires two extended displays with different scaling")
root=Path(sys.argv[1])
root.mkdir(exist_ok=False)
def bounds(widget):
    r=RECT()
    c.windll.user32.GetWindowRect(int(widget.winId()),c.byref(r))
    return [r.left,r.top,r.right,r.bottom]
class Probe(Pet):
    def move_toward(self,cursor):
        super().move_toward(cursor)
        pt=POINT()
        c.windll.user32.GetCursorPos(c.byref(pt))
        self.note("native",rect=bounds(self),point=[pt.x,pt.y],ratio=self.devicePixelRatioF())
pet=Probe(MotionPack(base),root/'events.jsonl',PoseEntries(base/'index.json',base/'pose-transitions.json'))
pet.setWindowTitle("V09 Dual Probe")
pet.setAttribute(Qt.WA_ShowWithoutActivating)
pet.move(1100,300)
pet.show()
panel=pet.quota_ui
last=''
def tick():
    global last
    path=root/'cmd'
    cmd=path.read_text('utf8').strip() if path.exists() else ''
    if cmd and cmd!=last:
        last=cmd
        op=cmd.split()[0]
        if op=='quit': pet.close(); return
        if op=='peek': pet.request_peek()
        if op=='hide': panel.detail.hide()
        if op in ('left','right'):
            panel.detail.hide()
            pet.clear_dock()
            pet.start_dock(op,sorted(app.screens(),key=lambda s:s.geometry().x())[op=='right'])
    data=dict(cmd=last,hwnd=int(pet.winId()),rect=bounds(pet),dpr=pet.devicePixelRatioF(),phase=pet.dock_phase,
              badge=bounds(panel.badge) if panel.badge.isVisible() else None,
              bid=int(panel.badge.winId()) if panel.badge.isVisible() else None,
              card=bounds(panel.detail) if panel.detail.isVisible() else None,action=pet.action)
    try:
        (root/'now.tmp').write_text(json.dumps(data))
        (root/'now.tmp').replace(root/'now.json')
    except PermissionError: pass
timer=QTimer()
timer.timeout.connect(tick)
timer.start(80)
QTimer.singleShot(300000,pet.close)
app.exec()

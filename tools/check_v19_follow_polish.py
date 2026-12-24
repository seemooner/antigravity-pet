from review_v19_rig_polish import *
from unittest.mock import patch
from PySide6.QtCore import QPoint
app=QApplication([])
w=Review();w.show();app.processEvents();w.timer.stop()
class Clock:
    def restart(self):return 16
w.clock=Clock()
with patch('review_v19_rig_polish.QCursor') as mouse:
    mouse.pos.return_value=QPoint(0,0)
    for size in (0,1):
        w.sizebox.setCurrentIndex(size);w.tick();app.processEvents()
        for x,y in ((-3000,-3000),(3000,3000)):
            mouse.pos.return_value=QPoint(x,y)
            for _ in range(30):w.tick()
            assert all(min(e)*1>.95 if x>0 else max(e)<-.95 for i,e in enumerate(w.eyes) if i!=3)
        w.pause()
        before=[e[:] for e in w.eyes]
        mouse.pos.return_value=QPoint(-3000,-3000)
        w.tick()
        assert before==w.eyes
        w.pause()
        l=w.images[0]
        mouse.pos.return_value=l.mapToGlobal(QPoint(l.width()//2,round(l.height()/2-l.height()*.11)))
        for _ in range(30):w.tick()
        assert max(map(abs,w.eyes[0]))<.03
        print(l.pixmap().width(),'PASS follow, pause, return')


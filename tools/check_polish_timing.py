from rig_v19_polish import *
a=QImage(1200,800,fmt);a.fill(C('#353345'));p=painter(a)
for row,(s,n,ts) in enumerate([(0,'wave_both',[0,.08,.12,.16,.25,.4]),(3,'stretch_rub',[.1,.2,.41,.5,.58,.73]),(2,'drink',[.08,.1,.15,.2,.26,.41]),(1,'shy',[0,.12,.15,.19,.23,.4])]):
    for col,t in enumerate(ts):
        p.drawImage(QRectF(200*col,200*row,200,200),rig(s,n,t),QRectF(46,20,226,226))
p.end();a.save(str(root.parent/'v19-polish'/'timing.png'))

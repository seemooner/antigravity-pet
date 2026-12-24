from rig_v19_polish import *
for n in ['idle','wave_both','drink','stretch_rub']:
    a=QImage(1252,313,fmt);a.fill(C('#44445c'));p=painter(a)
    for i in range(4):p.drawImage(i*313,0,rig(i,n,.28 if n=='stretch_rub' else .5))
    p.end();a.save(str(root.parent/'v19-polish'/f'{n}.png'))

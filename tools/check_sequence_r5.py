from review_v19_rig_r5 import *
a=QImage(1080,360,fmt);a.fill(QColor('#222335'));p=QPainter(a);p.setRenderHint(QPainter.SmoothPixmapTransform)
for j,t in enumerate([0,.115,.23,.38,.49,.54,.58,.63,.71,.82,.92,1]):
    p.drawImage(QRectF(j%6*180,j//6*180,180,180),draw(None,1,'stretch_rub',t,3))
p.end();a.save(str(out/'sequence.png'))

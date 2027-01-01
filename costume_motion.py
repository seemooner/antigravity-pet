import math
from PySide6.QtGui import QImage,QPainter,QColor,QPen,QPolygonF
from PySide6.QtCore import Qt,QPointF,QRectF
from tools.rig_v19_r5 import rig

fmt=QImage.Format_RGBA8888_Premultiplied
RIGGED={'idle','blink','ear_twitch','gaze_left','gaze_right','tail_glance','pat','shy','wave','wave_both','stretch_rub','yawn','drink'}
def draw(im,k,n,t,style,gaze=None,life=None,*,prepared=None):
    if n in RIGGED:
        im=rig(style,n,t,gaze,life,prepared=prepared)
        k=1
    a=QImage(320,320,fmt); a.fill(0)
    p=QPainter(a);p.setRenderHints(QPainter.SmoothPixmapTransform|QPainter.Antialiasing)
    phase=math.tau*t
    pulse=math.sin(math.pi*t)**2
    dx=0; dy=0; tilt=0
    if n.startswith('edge'):
        side=-1 if n.endswith('left') else 1
        dx=side*(196-67*(min(1,t*2) if 'enter' in n else 1+pulse))
        tilt=-side*8
    elif n in ('gaze_left','gaze_right','tail_glance'):
        side=-1 if n=='gaze_left' else 1
        dx=side*2*pulse; tilt=side*1.5*pulse
    elif n=='happy' and k==15:dy=-23*math.sin(math.pi*(t-.17)/.42)
    elif n=='hold':dy=-10-4*math.sin(phase);tilt=5*math.sin(phase)
    elif n=='lift':dy=-10*t
    elif n=='land' and k==13:dy=-10*(1-t/.09)
    elif n in ('wave','wave_both'):tilt=2.2*math.sin(phase*2-.3)*pulse;dy=-3.5*math.sin(phase*3)**2*pulse
    elif k==8:tilt=3*math.sin(phase*6)
    elif k==10:tilt=-3*math.sin(phase*2)
    elif k==12:dy=1.5*math.sin(phase*3)
    elif k==7:dy=-9*pulse
    elif n=='pat':dy=5*math.sin(phase*2)*pulse
    elif n=='ear_twitch':tilt=.7*math.sin(phase*6)*pulse
    elif n in ('stretch_rub','yawn'):
        dy=-8*math.sin(math.pi*max(0,min(1,(t-.12)/.5)))**2
        tilt=3.3*math.sin(math.pi*max(0,min(1,(t-.18)/.42)))**2-4*math.sin(math.pi*max(0,min(1,(t-.5)/.4)))**2
    else:dy=0 if (life and life.held) else -1.2*(1-math.cos(phase))
    if life and life.interrupted:
        dx*=1-life.release_mix
        tilt*=1-life.release_mix
        dy*=1-life.release_mix
    p.translate(160+dx,300+dy);p.rotate(tilt)
    h=270 if k!=17 else 274
    w=h*im.width()/im.height()
    p.drawImage(QRectF(-w/2,-h,w,h),im)
    if k in (17,15,12,10,4,6):
        color=['#ff658b','#edaaff','#bd92ff','#5de1fe'][style]
        for j in range(3):
            u=(t*3+j/3)%1
            x=(-1 if j==0 else 1)*(98+j*10)
            y=-122-u*130
            r=7*math.sin(math.pi*u)
            p.setBrush(QColor(color));p.setPen(QPen(QColor('white'),1))
            if k in (12,10):p.drawEllipse(QPointF(x,y),r*.6,r*.6)
            else:p.drawPolygon(QPolygonF([QPointF(x+math.cos(i*math.pi/4)*r*(.35 if i%2 else 1),y+math.sin(i*math.pi/4)*r*(.35 if i%2 else 1)) for i in range(8)]))
    p.end()
    return a


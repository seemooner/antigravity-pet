"""Build independent key-pose tracks from the approved costume atlases."""
from pathlib import Path
from rig_v19_polish import rig
from PySide6.QtGui import QImage,QPainter,QColor,QPen,QPolygonF
from PySide6.QtCore import Qt,QPointF,QRectF
import json,sys,math,hashlib
from lz4 import block
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from motion import MotionPack
base=root/'out/v184-final/package/AntigravityPet/assets'
out=root/'out/v19-polish'
original=MotionPack(base)
names=['rainbow','carbon','volt','soda']
fmt=QImage.Format_RGBA8888_Premultiplied
# Cels change on beats. No crossfade between different hands.
beats={
'idle':[(.59,1),(.62,2)],
'blink':[(.25,1),(.29,2),(.7,1),(.74,2)],
'lift':[(.15,1),(1,13)],'hold':[(1,13)],'land':[(.09,13),(.24,14),(.34,5)],
'quota':[(.09,1),(.16,5),(.85,17),(.93,5)],
'wave':[(.08,1),(.17,3),(.35,4),(.41,3),(.60,4),(.66,3),(.84,4),(.93,3)],
'pat':[(.12,1),(.27,5),(.75,2),(.88,5)],
'happy':[(.08,1),(.17,14),(.59,15),(.71,14),(.89,6)],
'shy':[(.11,1),(.23,5),(.84,16),(.94,5)],
'yawn':[(.1,1),(.32,8),(.68,7),(.82,8),(.9,2)],
'desk':[(.06,1),(.11,5),(.24,11),(.80,12),(.92,11),(.97,5)],
'stretch_rub':[(.05,1),(.12,3),(.39,8),(.46,5),(.53,6),(.76,7),(.83,6),(.9,5),(.96,2)],
'drink':[(.07,1),(.14,5),(.28,9),(.71,10),(.87,9),(.94,5)],
'wave_both':[(.05,1),(.14,5),(.32,6),(.39,5),(.57,6),(.63,5),(.79,6),(.91,5)],
'tail_glance':[(.16,1),(.3,3),(.7,16),(.84,3)]}
def cel(name,t):
    return next((k for end,k in beats.get(name,[]) if t<end),1)
def indices(image):
    return bytes(image.convertToFormat(QImage.Format_RGBA8888).constBits())[3::4]
RIGGED={'idle','blink','ear_twitch','gaze_left','gaze_right','tail_glance','pat','shy','wave','wave_both','stretch_rub','yawn','drink'}
def draw(im,k,n,t,style,gaze=None):
    if n in RIGGED:
        im=rig(style,n,t,gaze)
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
    elif n in ('wave','wave_both'):tilt=1.8*math.sin(phase*3)*pulse
    elif k==8:tilt=3*math.sin(phase*6)
    elif k==10:tilt=-3*math.sin(phase*2)
    elif k==12:dy=1.5*math.sin(phase*3)
    elif k==7:dy=-9*pulse
    elif n=='pat':dy=5*math.sin(phase*2)*pulse
    elif n=='ear_twitch':tilt=.7*math.sin(phase*6)*pulse
    elif n in ('stretch_rub','yawn'):dy=-6*math.sin(math.pi*t)**2
    else:dy=-1.2*(1-math.cos(phase))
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
def build(style):
    folder=out/names[style];folder.mkdir(exist_ok=True)
    atlas=QImage(str(root/'out/v19-poses'/f'{style}.png'))
    cels=[None]
    for i in range(16):
        x,y=i%4,i//4
        cels.append(atlas.copy(round(x*atlas.width()/4),round(y*atlas.height()/4),313,313))
    cels.append(QImage(str(root/'out/v19-design/lineup.png')).copy(43+style%2*575,0 if style<2 else 617,570,614 if style<2 else 637))
    tracks={};cache={}
    with (folder/'frames.bin').open('wb') as f:
        for name,tr in original.tracks.items():
            rows=[]
            for i,frame in enumerate(tr.frames):
                t=i/(len(tr.frames)-1)
                k=cel(name,t)
                a=draw(cels[k],k,name,t,style)
                raw=bytes(a.constBits())
                key=hashlib.sha256(raw).digest()
                if key not in cache:
                    payload=block.compress(raw,store_size=False)
                    cache[key]=(f.tell(),len(payload));f.write(payload)
                rows.append([*cache[key],0,0,320,320,frame[-1]])
            tracks[name]=dict(frames=rows,scale=1,offset=[0,0])
    (folder/'index.json').write_text(json.dumps(dict(schema=1,size=320,tracks=tracks)))
    print(names[style],len(cache),flush=True)
if __name__=='__main__':
    for i in range(4):build(i)


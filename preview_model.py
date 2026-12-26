"""Standalone pose sampler. The application has no dependency on the preview."""
from functools import lru_cache
from pathlib import Path
from math import pi, sin, cos
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QColor,QImage,QPainter,QPainterPath
from motion import MotionPack
from wardrobe import STYLES, COSTUMES, LABELS, costume_pack
from costume_motion import RIGGED,draw,fmt
from preview_layers import torso,neck,pivot,cheeks,poly
from pupil_follow import Pupils,centres
from preview_life import Life

ROOT=Path(__file__).resolve().parent/"out"
BASE=MotionPack(ROOT/"v184-final/package/AntigravityPet/assets")


def new():
    image=QImage(320,320,fmt)
    image.fill(0)
    return image


@lru_cache(5)
def load(key):
    return BASE if key=="original" else costume_pack(ROOT/"v19-polish"/key,BASE)


@lru_cache(20)
def raster(key,name,index):
    pack=load(key)
    track=pack.tracks[name]
    _,_,x,y,w,h,_=track.frames[index]
    raw=pack.decode(name,index)
    a=new()
    if raw:
        p=QPainter(a)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s=track.scale*320/pack.size
        p.drawImage(QRectF(x*s+160*(1-track.scale)+320*track.offset[0],
                           y*s+320*(1-track.scale)+320*track.offset[1],w*s,h*s),
                    QImage(raw,w,h,4*w,fmt))
        p.end()
    return a


@lru_cache(1)
def classic_parts():
    im=raster("original","idle",0)
    shapes=[[(112,27),(149,33),(156,51),(131,73),(111,65)],
            [(184,42),(221,22),(222,61),(202,70)],
            [(48,146),(94,149),(98,199),(118,203),(110,224),(46,222)],
            [(150,142),(137,135),(125,154),(108,174),(96,180),(100,200),(124,204),(146,171)],
            [(208,134),(222,149),(235,168),(257,179),(254,200),(228,204),(204,161)]]
    body=im.copy()
    parts=[]
    for points in shapes:
        path=poly(points)
        part=new()
        q=QPainter(part)
        q.setClipPath(path)
        q.drawImage(0,0,im)
        q.end()
        parts.append(part)
        p=QPainter(body)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillPath(path,Qt.black)
        p.end()
    return body,parts


def classic(life):
    im,parts=classic_parts()
    a=new()
    p=QPainter(a)
    p.setRenderHints(QPainter.SmoothPixmapTransform|QPainter.Antialiasing)
    try:
        for j,(x,y) in enumerate(((137,57),(204,55),(111,208))):
            p.save()
            if j<2:
                neck(p,life,179,124)
            pivot(p,x,y,(life.ears[j].x*.58 if j<2 else life.tail.x*.65))
            p.drawImage(0,0,parts[j])
            p.restore()
        torso(p,im,life,179,124,True)
        p.save()
        neck(p,life,179,124)
        pupils=Pupils()
        pupils.offsets=tuple((life.gaze[0]*v,life.gaze[1]*1.45) for v in (1.7,1.35))
        if life.blink>.42 or (life.mood=="relieved" and life.mood_left>1.23):
            p.save()
            lids=QPainterPath()
            lids.addEllipse(QRectF(150,81,59,31))
            p.setClipPath(lids)
            p.drawImage(0,0,raster("original","blink",57))
            p.restore()
        else:
            pupils.paint(p,im,QRectF(0,0,320,320),320,centres("idle",0))
        cheeks(p,life,179,99)
        p.restore()
        for j,(x,y) in enumerate(((143,144),(211,144))):
            p.save()
            effort=life.reach.x*(9+5*sin(9*(life.clock-life.grab_time)+j*2))
            pivot(p,x,y,life.sleeve.x*.38+effort*(1-2*j),0,-.6*life.breath)
            p.drawImage(0,0,parts[3+j])
            p.restore()
    finally:
        p.end()
    return a


def sample(key,name,phase,life=None,base_look=None):
    pack=load(key)
    tr=pack.tracks[name]
    i=tr.frame_at(min(tr.ends[-1]-1,max(0,int(phase*tr.ends[-1]))))
    if key in STYLES and name in RIGGED:
        gaze=life.gaze if life else base_look
        if name=="tail_glance" or (not life and name!="idle"):
            gaze=None
        frame=draw(None,1,name,phase,STYLES[key],gaze,life)
    elif life and key=="original" and name=="idle":
        frame=classic(life)
    else:
        frame=raster(key,name,i)
        if base_look and key=="original" and name=="idle":
            source=frame
            frame=source.copy()
            p=QPainter(frame)
            pupils=Pupils()
            pupils.offsets=tuple((base_look[0]*v,base_look[1]*1.45) for v in (1.7,1.35))
            pupils.paint(p,source,QRectF(0,0,320,320),320,centres("idle",phase))
            p.end()
    if not life:
        return frame
    a=new()
    p=QPainter(a)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    pivot(p,160,150,.72*life.spine.x+life.swing.x*.66,
          1.45*life.spine.x,life.bounce.x-life.breath*1.25)
    p.drawImage(0,0,frame)
    p.end()
    return a


def follow(t):
    return 235*sin(t*pi/2),118*cos(pi*t)


def plate(t,life,keys=COSTUMES,size=160,name="idle",phase=None):
    sheet=QImage(len(keys)*size,2*size,fmt)
    sheet.fill(QColor("#211e32"))
    p=QPainter(sheet)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    try:
        for i,key in enumerate(keys):
            for j,state in enumerate((None,life)):
                im=sample(key,name,t%4/4 if phase is None else phase,state,life.gaze if not j else None)
                p.drawImage(QRectF(i*size,j*size,size,size),im)
    finally:
        p.end()
    return sheet

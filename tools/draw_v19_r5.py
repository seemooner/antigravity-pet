"""Build independent key-pose tracks from the approved costume atlases."""
from pathlib import Path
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
'stretch_rub':[(.05,1),(.12,2),(.22,5),(.31,6),(.48,7),(.60,6),(.82,8),(.90,3),(.96,2)],
'drink':[(.07,1),(.14,5),(.28,9),(.71,10),(.87,9),(.94,5)],
'wave_both':[(.05,1),(.14,5),(.32,6),(.39,5),(.57,6),(.63,5),(.79,6),(.91,5)],
'tail_glance':[(.16,1),(.3,3),(.7,16),(.84,3)]}
def cel(name,t):
    return next((k for end,k in beats.get(name,[]) if t<end),1)
def indices(image):
    return bytes(image.convertToFormat(QImage.Format_RGBA8888).constBits())[3::4]
from costume_motion import draw, RIGGED, rig

"""Native QPainter frames, WebP muxing, motion and input regression."""
import sys,json,time,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from preview_v20 import QApplication,Player,Qt,QPointF,ACTIONS
from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from preview_model import *
from PIL import Image

OUT=ROOT/"v20"
OUT.mkdir(exist_ok=True)
app=QApplication([])
w=Player()
w.show()
app.processEvents()
scene=w.scene
scene.timer.stop()
scene.auto=False
scene.key="rainbow"
for size in (256,320):
    scene.size_px=size
    pos=scene.center().toPoint()
    QTest.mouseMove(scene,pos)
    QTest.mouseMove(scene,pos+QPoint(130,-95))
    for _ in range(40):scene.advance(1/60)
    print(size,scene.pointer,scene.life.gaze,flush=True)
    assert scene.life.gaze[0]>.45 and scene.life.gaze[1]<-.1
    QTest.mousePress(scene,Qt.LeftButton,Qt.NoModifier,pos)
    QTest.mouseMove(scene,pos-QPoint(130,42))
    for _ in range(24):scene.advance(1/60)
    assert scene.life.held and scene.offset.x()<-80 and scene.life.reach.x>.9
    QTest.mouseRelease(scene,Qt.LeftButton,Qt.NoModifier,pos-QPoint(130,42))
    for _ in range(100):scene.advance(1/60)
    assert not scene.life.held and scene.offset.manhattanLength()<.1 and abs(scene.life.bounce.x)<.05
    scene.play("wave_both")
    scene.play("shy")
    assert scene.pending=="shy" and scene.name=="wave_both"
    for _ in range(260):scene.advance(1/60)
    assert scene.name=="shy"
    for _ in range(180):scene.advance(1/60)
    assert scene.name=="idle"
for style in COSTUMES:
    scene.key=style
    scene.play("stretch_rub")
    for _ in range(155):scene.advance(1/60)
    assert scene.name=="stretch_rub"
    pos=scene.center().toPoint()
    QTest.mousePress(scene,Qt.LeftButton,Qt.NoModifier,pos)
    assert scene.name=="stretch_rub" and scene.life.held
    for _ in range(22):scene.advance(1/60)
    assert scene.name==("stretch_rub" if style=="original" else "idle")
    QTest.mouseRelease(scene,Qt.LeftButton,Qt.NoModifier,pos)
    for _ in range(310):scene.advance(1/60)
    assert scene.name=="idle"
scene.key="rainbow"
scene.auto=True
scene.next=scene.life.clock+.1
scene.advance(.06)
scene.advance(.06)
assert scene.name=="tail_glance"
for key in STYLES:
    for dx,dy in ((280,-180),(-280,180)):
        l=Life()
        for _ in range(50): l.advance(.02,(dx,dy))
        sample(key,"drink",.5,l)
        lip,straw=l.contact
        assert (lip-straw).manhattanLength()<.01
w.grab().save(str(OUT/"player.png"))
w.close()

def append(frames,canvas):
    raw=canvas.convertToFormat(QImage.Format_RGBA8888)
    frames.append(Image.frombytes("RGBA",(raw.width(),raw.height()),bytes(raw.constBits())))

def encode(frames,name):
    path=OUT/(name+".webp")
    frames[0].save(path,save_all=True,append_images=frames[1:],duration=50,
                   loop=0,quality=88,method=2)
    with Image.open(path) as f:
        assert f.n_frames>len(frames)*.9
        for i in range(f.n_frames):
            f.seek(i)
            f.load()

def strip(life,n,phase,keys,width):
    sheet=QImage(len(keys)*width,width,fmt)
    sheet.fill(QColor("#211e32"))
    p=QPainter(sheet)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    try:
        for j,key in enumerate(keys):
            im=sample(key,n,phase,life)
            if key in STYLES:
                assert len(life.joints)==2
                if n=="drink" and .43<phase<.64:
                    lip,straw=life.contact
                    assert (lip-straw).manhattanLength()<.01
                for sh,el,wr in life.joints:
                    assert all(0<v.x()<313 and 0<v.y()<313 for v in (sh,el,wr))
            p.drawImage(QRectF(j*width,0,width,width),im)
    finally:
        p.end()
    return sheet

def montage():
    life=Life()
    for name in ("wave_both","stretch_rub","drink","grab","shy"):
        shots=[]
        for j in range(7):
            t=(.04,.21,.34,.50,.66,.79,.94)[j]
            if name=="grab" and j==1:life.grab()
            if name=="grab" and j==5:life.drop()
            if name=="shy":life.respond("shy")
            for i in range(15):life.advance(1/60,(145,-70),850*cos(j))
            shots.append(strip(life,"idle" if name=="grab" else name,t,COSTUMES,210))
        sheet=QImage(1050,7*210,fmt)
        p=QPainter(sheet)
        for j,a in enumerate(shots):p.drawImage(0,j*210,a)
        p.end()
        sheet.save(str(OUT/(name+".png")))

def measure():
    result={}
    for key in COSTUMES:
        for side in (256,320):
            timings=[]
            l=Life()
            for name in ["idle",*ACTIONS.values()]:
                for j in range(17):
                    start=time.perf_counter()
                    l.advance(1/60,follow(j/5))
                    im=sample(key,name,j/16,l)
                    if side==256:im=im.scaled(256,256,Qt.KeepAspectRatio,Qt.SmoothTransformation)
                    timings.append((time.perf_counter()-start)*1000)
                    assert not im.isNull() and im.width()==side
            result[f"{key}-{side}"]={"frames":len(timings),"p95_ms":round(sorted(timings)[int(.95*len(timings))],3)}
    (OUT/"timings.json").write_text(json.dumps(result,indent=2),"utf8")
    print(result,flush=True)


def reel():
    l=Life()
    frames=[]
    for j in range(80):
        t=j*.05
        l.advance(.05,follow(t))
        append(frames,plate(t,l))
    encode(frames,"follow")
    frames=[]
    l=Life()
    for name,seconds,mood in (("wave_both",4.2,"joy"),("grab",3.5,"startled"),("shy",2.4,"shy"),
                              ("drink",5.6,"relieved"),("stretch_rub",7.6,"sleepy")):
        l.respond(mood)
        count=round(seconds*20)
        for i in range(count):
            t=i/(count-1)
            if name=="grab":
                if i==6:l.grab()
                if i==48:l.drop()
            l.advance(.05,follow(l.clock),930*cos(12*t) if l.held else 0)
            append(frames,strip(l,"idle" if name=="grab" else name,t,COSTUMES,160))
    encode(frames,"actions")
    frames=[]
    l=Life()
    for j in range(80):
        if j==20:l.grab(True)
        if j==55:l.drop()
        l.advance(.05,(180,-65),680*sin(j*.32) if l.held else 0.)
        a=QImage(1000,200,fmt)
        a.fill(QColor("#211e32"))
        p=QPainter(a)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        for k,key in enumerate(COSTUMES):
            holding=j>=26 and key!="original"
            name="idle" if holding else "stretch_rub"
            phase=(j-26)/80 if holding else .21+j*.05/7.6
            p.drawImage(QRectF(k*200,0,200,200),sample(key,name,phase,l))
        p.end()
        append(frames,a)
    encode(frames,"interrupt")

if __name__=="__main__":
    montage()
    measure()
    reel()
    (OUT/"index.html").write_bytes(Path(__file__).with_name("v20_review.html").read_bytes())
    print("PASS input, queue, autonomy, pose bounds, two sizes and animated decode")

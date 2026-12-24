"""Render separate transparent motion studies from the supplied 720px character rig."""
from math import atan2, cos, degrees, pi, sin
from pathlib import Path
import sys

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

RIG = Path(__file__).resolve().parents[3] / "catgirl-assets/raw/ag-feedback-rig"
INK, GOLD, SKIN = "#322044", "#ffdc92", "#ffe3d5"
POINT = QPointF
CLIPS = {"desk": 4.8, "rub": 3.2, "drink": 4.0, "wave": 3.6}


def smooth(x):
    x = max(0, min(1, x))
    return x*x*(3-2*x)


def gradient(a, b, c, width):
    g = QLinearGradient(-width, 0, width, 0)
    for k, color in ((0, a), (.5, b), (1, c)):
        g.setColorAt(k, QColor(color))
    return g


def paint(p, fill, edge=INK, width=2.5):
    p.setBrush(QColor(fill) if isinstance(fill, str) else fill)
    p.setPen(QPen(QColor(edge), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin) if edge else Qt.NoPen)


def poly(p, *points):
    p.drawPolygon(QPolygonF([POINT(x, y) for x, y in points]))


def star(p, x, y, r):
    paint(p, GOLD, INK, 1.6)
    poly(p, (x,y-r), (x+3,y-3), (x+r,y), (x+3,y+3),
         (x,y+r), (x-3,y+3), (x-r,y), (x-3,y-3))
    paint(p, "#fcf5ff", None)
    p.drawEllipse(POINT(x,y), 2, 2)


def sleeve(p, start, end, cuff):
    delta = end-start
    length = delta.manhattanLength() if delta.x()*delta.y() == 0 else (delta.x()**2+delta.y()**2)**.5
    p.save()
    p.translate(start)
    p.rotate(degrees(atan2(delta.y(), delta.x()))-90)
    w = 32 if cuff else 21
    path = QPainterPath(POINT(-17, 0))
    path.cubicTo(-16, -23, 16, -23, 17, 0)
    path.quadTo(19,length*.56,w,length)
    path.quadTo(0,length+9,-w,length)
    path.quadTo(-18,length*.62,-17,0)
    paint(p, gradient("#44257d","#a57aee","#281947",w))
    p.drawPath(path)
    paint(p, "#f5e8ff", "#af8fcf", 1.5)
    poly(p, (-12,0), (3,8), (w-9,length-5), (-w+8,length-5))
    if cuff:
        paint(p, "#322155", GOLD, 2)
        poly(p, (-w+4,length-12), (w-4,length-12), (w,length), (0,length+5), (-w,length))
        star(p, 0, length-11, 11)
    p.restore()


def hand(p, wrist, side, angle, curl):
    # Palm, thumb and four articulated fingers share one local wrist origin.
    p.save()
    p.translate(wrist)
    p.rotate(angle)
    p.scale(side, 1)
    paint(p, SKIN)
    p.drawRoundedRect(QRectF(-14,-26,28,31), 11, 11)
    for outline in (True, False):
        for i, length in enumerate((17,20,18,13)):
            x = (i-1.5)*6.4
            p.save()
            p.translate(x,-20)
            p.rotate((i-1.5)*(13-10*curl))
            p.setPen(QPen(QColor(INK if outline else SKIN), 9.6 if outline else 6.4,
                          Qt.SolidLine, Qt.RoundCap))
            p.drawLine(POINT(0,0), POINT(0,-length*(1-.87*curl)))
            p.restore()
        p.setPen(QPen(QColor(INK if outline else SKIN), 11 if outline else 7.5,
                      Qt.SolidLine, Qt.RoundCap))
        p.drawLine(POINT(-10,-10), POINT(-22+16*curl,-22+6*curl))
    paint(p, SKIN, None)
    p.drawEllipse(POINT(0,-14),12,10)
    paint(p, Qt.NoBrush, "#ca858b", 1.3)
    if curl > .55:
        for x in (-6, 0, 6):
            p.drawLine(POINT(x,-21), POINT(x,-16))
    else:
        p.drawArc(QRectF(-11,-18,16,12), 40*16, 92*16)
    p.restore()


def cup(p, center):
    p.save()
    p.translate(center)
    paint(p, Qt.NoBrush, INK, 9)
    p.drawLine(POINT(-4,-22), POINT(2,-65))
    paint(p, Qt.NoBrush, "#ffb3be", 5)
    p.drawLine(POINT(-4,-22), POINT(2,-65))
    paint(p, gradient("#694791","#c3a0fb","#694791",38))
    poly(p, (-38,-29),(38,-29),(29,37),(-29,37))
    paint(p, "#ffebcb")
    p.drawRoundedRect(QRectF(-41,-36,82,13),6,6)
    star(p,0,4,16)
    p.restore()


def render(layers, name, t):
    a = smooth(t/.27)*smooth((1-t)/.28)
    # Reach the cup before lifting it. Return it before opening the fingers.
    reach = smooth(t/.145)*smooth((1-t)/.145)
    if name == "drink":
        a = smooth((t-.145)/.2)*smooth((.855-t)/.2)
    beat = sin(6*pi*t)
    breath = sin(pi*t)**2
    dy = {"desk": 128, "rub": 9, "drink": 2, "wave": -10}[name]*a + 3*breath*beat
    image = QImage(720,720,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.save()
    y = 675-287*a
    if name == "desk":
        p.setClipRect(QRectF(0,0,720,y+5))
    p.translate(0,dy)
    p.drawImage(0,0,layers["body-clean"])
    closed = a if name in ("desk", "rub") else a*max(0,cos(6*pi*t))**8
    if closed > .18:
        p.drawImage(0,0,layers["smile" if closed > .65 else "half"])
    p.restore()
    if name == "desk" and a > 0:
        p.save()
        p.setOpacity(min(1., a*6))
        paint(p, gradient("#362655","#643b93","#352852",560))
        p.drawRoundedRect(QRectF(96,y,538,287*a+7), 14,14)
        paint(p, "#9671bf", GOLD, 3)
        p.drawRoundedRect(QRectF(85,y,560,32), 9,9)
        star(p,400,y+38,15)
        p.restore()
    mug = POINT(406, 423-99*a+dy)
    palms = []
    for side in (-1,1):
        shoulder = POINT(338 if side<0 else 453, 331+dy)
        wrist = POINT(395+side*126,409+dy)
        elbow = POINT(395+side*88,373+dy)
        angle = side*130
        curl = .18
        if name == "wave":
            goal = POINT(395+side*(149+12*beat),248+dy+side*6*beat)
            joint = POINT(395+side*122,347+dy)
            final = side*(8+26*sin(10*pi*t))
            curl *= 1-a
        elif name == "rub":
            goal = POINT((360 if side<0 else 445)+side*6*beat,260+dy+side*4*beat)
            joint = POINT(395+side*96,326+dy)
            final = -side*(26+8*beat)
            curl += .82*a
        elif name == "desk":
            goal = POINT(401+side*45,398+3*beat)
            joint = POINT(398+side*103,399)
            final = -side*79
            curl += .47*a
        else:
            goal = mug + POINT(side*39,15)
            joint = POINT(395+side*99,391+dy)
            final = side*327
            curl += .77*smooth((reach-.48)/.52)
            wrist += (goal-wrist)*reach
            elbow += (joint-elbow)*reach
            angle += (final-angle)*reach
        if name in ("rub", "desk"):
            final += side*360
        wrist += (goal-wrist)*a
        elbow += (joint-elbow)*a
        angle += (final-angle)*a
        p.save()
        if name == "desk":
            p.setClipRect(QRectF(0,0,720,y+10))
        sleeve(p,shoulder,elbow,False)
        p.restore()
        sleeve(p,elbow,wrist,True)
        palms.append((wrist,side,angle,curl))
    for label in ("shoulder-cover-left", "shoulder-cover-right"):
        p.save()
        if name == "desk":
            p.setClipRect(QRectF(0,0,720,y))
        p.drawImage(POINT(0,dy), layers[label])
        p.restore()
    if name == "drink" and reach > .4:
        p.save()
        show = smooth((reach-.4)/.6)
        p.setOpacity(show)
        cup(p,mug+POINT(0,24*(1-show)))
        p.restore()
    for args in palms:
        hand(p,*args)
    p.end()
    return image


def main(folder, full):
    folder.mkdir(exist_ok=True, parents=True)
    layers = {n: QImage(str(RIG/(n+".png"))) for n in
              ("body-clean", "shoulder-cover-left", "shoulder-cover-right")}
    for face in ("half","smile"):
        layers[face] = QImage(str(RIG/"pat"/f"pat-face-{face}.png"))
    assert all(im.width()==720 for im in layers.values())
    sheet = QImage(1280,1024,QImage.Format_ARGB32_Premultiplied)
    sheet.fill(0xff40394f)
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    for row,name in enumerate(CLIPS):
        for col,t in enumerate((0,.15,.31,.52,.81)):
            frame = render(layers,name,t)
            painter.drawImage(QRectF(256*col,256*row,256,256),frame)
    painter.end()
    sheet.save(str(folder/"study.png"))
    (folder/"index.html").write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>白龙 · V1.6 动作试片</title>
<style>
body{margin:4vh auto;padding:0 20px;max-width:900px;background:#211e31;color:#f7f1ff;font:16px system-ui}
h1{font-size:24px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:12px}
figure{margin:0;background:#3b354c;text-align:center;border-radius:18px;padding:10px 0 16px}
img{max-width:100%}figure img{display:block;margin:auto;width:320px}
input:checked~main img{width:256px}p,label{color:#e0cfea}main{margin-top:16px}
</style><h1>白龙 · V1.6 动作试片</h1>
<input type="checkbox" id="small"><label for="small">缩小到 256 像素（默认 320）</label>
<main>""" + "".join(f'<figure><img src="{key}.webp" alt="{title}"><figcaption>{title} · {CLIPS[key]} 秒</figcaption></figure>'
                    for key,title in zip(CLIPS, ("趴桌","揉眼睛","喝饮料","双手挥手"))) +
        """</main><h2>视线对照</h2><p>从左到右为平视、向上、向下。从上到下为正面、左转、右转。</p>
<img src="pupils-320.png" alt="双眼视线局部放大"></html>""", encoding="utf8")
    if not full:
        return
    for name,duration in CLIPS.items():
        count = round(duration*30)
        frames = []
        for i in range(count):
            im = render(layers,name,i/(count-1)).scaled(480,480,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            im = im.convertToFormat(QImage.Format_RGBA8888)
            frames.append(Image.frombytes("RGBA",(480,480),bytes(im.constBits())))
        times = [round((i+1)*1000/30)-round(i*1000/30) for i in range(count)]
        path = folder/f"{name}.webp"
        frames[0].save(path,save_all=True,append_images=frames[1:],duration=times,
                       loop=0,quality=94,method=3)
        with Image.open(path) as seq:
            total = 0
            first = seq.convert("RGBA")
            for i in range(seq.n_frames):
                seq.seek(i)
                seq.load()
                total += seq.info["duration"]
                assert seq.getpixel((0,0))[3] == 0
            assert total == sum(times)
            from PIL import ImageChops, ImageStat
            difference = ImageChops.difference(first, seq.convert("RGBA"))
            assert max(ImageStat.Stat(difference).mean) < 2
            print(name,seq.n_frames,total,flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--full" in sys.argv)

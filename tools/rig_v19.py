"""Articulated V1.9 pose renderer, coordinates in 313px model space."""
from math import sin,cos,pi,radians,atan2,degrees,sqrt,hypot,exp
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import QPointF as V,QRectF,Qt
from PySide6.QtGui import QImage,QPainter,QPainterPath,QColor as C,QPen,QLinearGradient,QPolygonF
root=Path(__file__).resolve().parents[1]/'out/v19-poses'
fmt=QImage.Format_RGBA8888_Premultiplied
ink='#42213e'
# eyes, shoulder sockets, ears, tail root, fabric palette, cuff
spec=[
((143,100,181,98),(142,143,187,143),((101,26,140,41,108,72),(177,38,211,22,215,71)),(108,218),('#ffe5dc','#fff4ee','#ffbaaa','#9156ef'),7),
((159,106,197,102),(159,147,200,147),((109,22,151,38,118,68),(190,33,229,16,233,60)),(122,215),('#49344f','#766087','#22182e','#b794db'),11),
((146,115,187,111),(147,154,192,154),((90,35,128,43,103,84),(186,39,219,25,224,72)),(109,226),('#332042','#744f98','#1d1632','#d897ff'),10),
((153,106,194,101),(151,150,207,148),((101,26,145,42,110,78),(189,34,224,18,232,71)),(130,220),('#e4eeff','#fffdee','#86affe','#3096ff'),14)]
def poly(points):
    path=QPainterPath();path.addPolygon(QPolygonF([V(*p) for p in points]));path.closeSubpath();return path
def soft(a,b,t):
    u=min(1,max(0,(t-a)/(b-a)));return u*u*(3-2*u)
def gate(a,b,c,d,t):return soft(a,b,t)*(1-soft(c,d,t))
def pen(c,w):return QPen(C(c),w,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin)
def blank():
    a=QImage(313,313,fmt);a.fill(0);return a
def painter(a):
    p=QPainter(a);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform);return p
@lru_cache(None)
def layers(s):
    atlas=QImage(str(root/f'{s}.png'))
    im=atlas.copy(0,0,313,313).convertToFormat(fmt)
    closed=atlas.copy(313,0,313,313).convertToFormat(fmt)
    eyes,arms,ears,(x,y),colors,w=spec[s]
    body=im.copy();p=painter(body);pieces=[]
    for a,b,c,d,e,f in ears:
        # Follow the hairline at the base of each ear.
        left=a<c and e<c
        pts=[(a-5,b-6),(c+1,d-2),(e,f+2),(a-7,f)] if left else [(a-1,b-2),(c+5,d-5),(e+5,f),(e,f+1)]
        pieces.append(poly(pts))
    pieces.append(poly([(0,y-2),(x-8,y-2),(x+1,y+13),(x-10,y+26),(x+17,y+44),(x+17,310),(0,310)]))
    parts=[]
    for path in pieces:
        a=blank();q=painter(a);q.setClipPath(path);q.drawImage(0,0,im);q.end();parts.append(a)
        p.setCompositionMode(QPainter.CompositionMode_Clear);p.fillPath(path,Qt.black)
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    # Behind the arms: locks of hair and a continuation of the garment.
    masks=[
    [[(144,132),(150,167),(121,201),(94,196),(94,181),(118,171),(135,139)],[(182,131),(195,136),(217,175),(233,182),(231,201),(203,194),(181,163)]],
    [[(160,137),(169,158),(144,198),(115,213),(109,196),(133,174)],[(197,137),(209,141),(238,181),(257,193),(254,210),(223,197),(202,173)]],
    [[(143,145),(156,157),(143,190),(119,220),(95,221),(97,201),(121,177)],[(189,144),(201,150),(218,182),(239,203),(237,220),(211,215),(187,179)]],
    [[(143,138),(163,156),(145,196),(118,218),(96,212),(102,189),(126,167)],[(201,135),(215,141),(242,179),(254,202),(244,217),(213,205),(191,168)]]]
    for side,pts in enumerate(masks[s]):
        path=poly(pts);g=QLinearGradient(0,140,0,218)
        for u,col in zip([0,.55,1],([('#596dee','#ffc35f','#ffec9b'),('#8061e7','#f475b3','#ff91bb')][side],('#24182c','#654376','#261d37'),('#5744bd','#a266dd','#6337a3'),('#76c4ff','#92e3df','#f9a2cb'))[s]):g.setColorAt(u,C(col))
        p.save();p.setClipPath(path)
        sign=1 if side else -1
        # Use the outer hair locks as the back layer at the shoulder.
        p.fillPath(path,g)
        p.drawImage(-sign*26,0,im)
        cx=(arms[0]+arms[2])/2
        for j in range(5):
            line=QPainterPath(V(cx+sign*(24+j*5),126))
            line.cubicTo(cx+sign*24,154,cx+sign*(86-j*5),181,cx+sign*(47+j*5),213)
            p.setPen(pen(['#63ffffff','#38401046'][j%2],2+j%2));p.setBrush(Qt.NoBrush);p.drawPath(line)
        garment=QPainterPath(V(cx+sign*18,130))
        garment.cubicTo(cx+sign*14,169,cx+sign*30,181,cx+sign*54,203)
        garment.quadTo(cx+sign*50,213,cx+sign*23,205)
        garment.lineTo(cx,207);garment.lineTo(cx,132);garment.closeSubpath()
        cloth=QLinearGradient(cx,160,cx+sign*54,191)
        for u,c in zip([0,.45,.74,1],(('#ab90fc','#faf4ff','#d3beff','#faf7ff'),('#291732','#774b81','#422950','#ad90bc'),('#19132b','#654398','#28203d','#9674c9'),('#6592eb','#f5faff','#a4d4ff','#fff2eb'))[s]):cloth.setColorAt(u,C(c))
        p.setPen(pen(ink,1.35));p.setBrush(cloth);p.drawPath(garment)
        p.setPen(pen(colors[3],2));p.drawLine(V(cx+sign*21,162),V(cx+sign*46,200))
        p.restore()
    p.end()
    return im,body,parts,closed

def limb(p,s,side,shoulder,wrist,spread,angle,lag):
    # Two linked segments. Restrict wrist reach before solving elbow position.
    colors,w=spec[s][-2:]
    v=wrist-shoulder;d=max(.01,hypot(v.x(),v.y()));u=v/d
    d=min(d,63);wrist=shoulder+u*d
    elbow=shoulder+u*(d*.5)+V(side*sqrt(max(0,32**2-(d*.5)**2))*.68,7)
    for a,b,r in [(shoulder,elbow,w*.85),(elbow,wrist,w)]:
        d=b-a;length=max(1,hypot(d.x(),d.y()));normal=V(-d.y()/length,d.x()/length)
        g=QLinearGradient(a-normal*r,a+normal*r)
        for stop,col in zip((0,.18,.5,.78,1),(colors[2],colors[0],colors[1],colors[0],colors[2])):
            g.setColorAt(stop,C(col))
        p.setPen(pen(ink,2*r+2));p.drawLine(a,b)
        p.setPen(QPen(g,2*r,Qt.SolidLine,Qt.RoundCap));p.drawLine(a,b)
        if s:
            for f in (.30,.48):
                mid=a+d*f
                p.setPen(pen('#68ffffff',1.4));p.drawLine(mid+normal*r*.7,mid-normal*r*.6+d*.12)
            p.setPen(pen(colors[3],1.5));p.drawLine(a+normal*r*.75,b+normal*r*.75)
    if s:
        p.setPen(pen(ink,1));p.setBrush(C(colors[3]))
        p.drawEllipse(shoulder,4,4)
        p.setBrush(C('#fff3cd'));p.drawEllipse(shoulder,2,2)
    p.save();p.translate(wrist);p.rotate(degrees(atan2(wrist.y()-elbow.y(),wrist.x()-elbow.x()))-90+lag)
    p.setPen(pen(ink,1.2));p.setBrush(C(colors[3]));p.drawRoundedRect(QRectF(-w-1,-5,2*w+2,7),3,3)
    p.setPen(pen('#fff1df',1));p.drawLine(V(-w+2,-3),V(w-2,-3));p.restore()
    p.save();p.translate(wrist);p.rotate(angle);p.scale(side,1)
    p.setBrush(C('#ffe0d3'));p.setPen(pen(ink,1.4))
    # Single palm contour with individual fingertips and continuous wrist.
    hand=QPainterPath();hand.moveTo(-5,0);hand.quadTo(-7,6,-7,10)
    hand.quadTo(-10,14,-8,16);hand.quadTo(-6,18,-4,14)
    for x,h in [(-3,21),(1,23),(5,21),(8,18)]:
        xx=x*(1+.26*spread);yy=13+(h-13)*spread
        hand.quadTo(xx-1.7,yy,xx,yy);hand.quadTo(xx+1.8,yy,xx+1.8,12)
    hand.quadTo(10,6,5,0);hand.closeSubpath();p.drawPath(hand);p.restore()

def rig(s,n,t,gaze=None):
    im,body,parts,closed=layers(s)
    eyes,arms,ears,(tx,ty),colors,w=spec[s]
    phase=t*2*pi
    a=blank();p=painter(a)
    pulse=gate(0,.18,.8,1,t)
    for j,(layer,(x,y),angle) in enumerate(zip(parts,[(ears[0][2]-13,ears[0][3]+9),(ears[1][0]+14,ears[1][1]+8),(tx-14,ty+6)],
        [-1,1,1])):
        if j<2:
            u=t-.06*j
            r=angle*((18 if n=='ear_twitch' else 6)*(exp(-((u-.3)/.042)**2)-.55*exp(-((u-.38)/.05)**2))+1.7*sin(phase+j))
        else:r=(16 if n=='tail_glance' else 7)*sin(phase*2-.6)+3*sin(phase)
        p.save();p.translate(x,y);p.rotate(r);p.drawImage(-int(x),-int(y),layer);p.restore()
    p.drawImage(0,0,body)
    gx,gy=gaze if gaze is not None else ((-1 if n=='gaze_left' else 1 if n=='gaze_right' else -.85 if n=='tail_glance' else .18*sin(phase))*pulse,.18*sin(phase*2))
    blink=max(gate(.24,.27,.285,.325,t),gate(.7,.73,.75,.79,t)) if n=='blink' else gate(.58,.6,.616,.64,t) if n=='idle' else 0
    rub=gate(.055,.16,.35,.44,t) if n in ('stretch_rub','yawn') else 0
    stretch=gate(.42,.55,.75,.91,t) if n in ('stretch_rub','yawn') else 0
    cup=gate(.04,.23,.82,.96,t) if n=='drink' else 0
    sip=gate(.2,.35,.68,.82,t) if n=='drink' else 0
    blink=max(blink,rub,stretch,sip,gate(.18,.32,.64,.84,t) if n=='pat' else 0)
    if blink>.5:
        p.save()
        path=QPainterPath();path.addEllipse(QRectF(eyes[0]-19,eyes[1]-27,78,48))
        p.setClipPath(path)
        p.drawImage([0,6,0,4][s],0,closed)
        p.restore()
    else:
        for x,y in (eyes[:2],eyes[2:]):
            p.save()
            path=QPainterPath();path.addEllipse(QRectF(x-10,y-8,20,16));p.setClipPath(path)
            p.fillPath(path,C('#fff4f1'))
            p.drawImage(QRectF(x-9+gx*2.4,y-9+gy*1.7,18,18),im,QRectF(x-9,y-9,18,18))
            p.restore()
    center=(eyes[0]+eyes[2])/2
    cupy=224-36*cup-30*sip+(eyes[1]-100)
    for j,side in enumerate((-1,1)):
        sh=V(*arms[j*2:j*2+2]);u=t-.016*j
        wave=gate(.035,.235,.765,.975,u) if n=='wave_both' or (n=='wave' and j) else 0
        shy=gate(.08,.30,.71,.95,u) if n=='shy' else 0
        swing=sin(phase*3-.45*j)
        target=sh+V(side*37,44)
        angle=-side*49;spread=.6
        def aim(dest,factor,rot,openness):
            nonlocal target,angle,spread
            target=target*(1-factor)+dest*factor
            angle+=(rot-angle)*factor
            spread+=(openness-spread)*factor
        aim(sh+V(side*(45+swing*8),-22+6*cos(phase*3)),wave,side*(-163+22*swing),1)
        aim(sh+V(side*26,-55),stretch,-side*159,.55)
        if not j:aim(V(eyes[0]-5+3*sin(phase*10),eyes[1]+14+2*sin(phase*8)),rub,-185,0)
        aim(V(center+side*28,eyes[1]+29),shy,-side*198,.15)
        aim(V(center+side*24,cupy+3),cup,side*90,.08)
        limb(p,s,side,sh,target,spread,angle,side*6*sin(phase*3-.6)*wave)
    if cup>.001:
        p.save();p.setOpacity(min(1,cup*4));p.translate(center,cupy)
        p.setPen(pen('#654263',3));p.drawLine(V(0,-16),V(0,-34))
        p.setPen(pen(ink,1.6));p.setBrush(C('#fff8ec'))
        p.drawPath(poly([(-16,-17),(16,-17),(12,18),(-12,18)]))
        p.setBrush(C(colors[3]));p.drawRoundedRect(QRectF(-18,-21,36,6),3,3)
        for i,c in enumerate(['#ff8080','#ffc048','#68cfb4','#59a5ff']):
            p.setPen(pen(c,2));p.drawArc(QRectF(-10+i*2,-6+i*2,20-i*4,20-i*4),0,180*16)
        for side in (-1,1):
            p.setBrush(C('#ffe2d8'));p.setPen(pen(ink,1))
            p.drawRoundedRect(QRectF(11 if side==1 else -22,-5,11,15),4,4)
            for yy in (0,4):
                p.setPen(pen('#d58c93',.8));p.drawLine(V(side*12,yy),V(side*17,yy))
        p.restore()
    p.end()
    return a


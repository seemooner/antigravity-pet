"""Articulated V1.9 pose renderer, coordinates in 313px model space."""
from math import sin,cos,pi,radians,atan2,degrees,sqrt,hypot,exp
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import QPointF as V,QRect,QRectF,Qt
from PySide6.QtGui import QImage,QPainter,QPainterPath,QColor as C,QPen,QLinearGradient,QPolygonF
from costume_paths import ROOT
root = ROOT / "v19-poses"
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
@lru_cache(64)
def pen(c,w):return QPen(C(c),w,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin)
def _part_polys(s):
    _, _, ears, (x, y), _, _ = spec[s]
    pieces = []
    for a,b,c,d,e,f in ears:
        # Follow the hairline at the base of each ear.
        left=a<c and e<c
        pts=[(a-5,b-6),(c+1,d-2),(e,f+2),(a-7,f)] if left else [(a-1,b-2),(c+5,d-5),(e+5,f),(e,f+1)]
        pieces.append(poly(pts))
    pieces.append(poly([(0,y-2),(x-8,y-2),(x+1,y+13),(x-10,y+26),(x-11 if s in (1,3) else x+8,y+44),(x-11 if s in (1,3) else x+8,310),(0,310)]))
    return pieces
@lru_cache(None)
def _layer_rects(s):
    bounds = QRect(0, 0, 313, 313)
    part_rects = tuple(path.boundingRect().adjusted(-2,-2,2,2).toAlignedRect().intersected(bounds) for path in _part_polys(s))
    eyes = spec[s][0]
    closed_rect = QRectF(eyes[0]-21, eyes[1]-29, 82, 52).toAlignedRect().intersected(bounds)
    return part_rects, closed_rect
def blank():
    a=QImage(313,313,fmt);a.fill(0);return a
def painter(a):
    p=QPainter(a);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform);return p
_prepared = {}


def _atlas_state(path):
    stat = path.stat()
    return path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def layers(s, *, atlas=None, state=None, atlas_path=None, source=None, publish=True):
    path = atlas_path or root / f'{s}.png'
    current = _atlas_state(path)
    if state is not None and current != state:
        raise ValueError("Costume atlas changed during refresh")
    if atlas is None:
        if s in _prepared and _prepared[s][0] == current:
            return _prepared[s][1]
        atlas = QImage(str(path))
        if _atlas_state(path) != current:
            raise ValueError("Costume atlas changed during refresh")
    built = _layers_from_image(s, atlas)
    if _atlas_state(path) != current:
        raise ValueError("Costume atlas changed during refresh")
    if publish:
        _prepared[s] = current, built, source
    return built


def _layers_from_image(s, atlas):
    if atlas.width() < 626 or atlas.height() < 313:
        raise ValueError("Invalid costume atlas")
    im=atlas.copy(0,0,313,313).convertToFormat(fmt)
    closed=atlas.copy(313,0,313,313).convertToFormat(fmt)
    eyes,arms,ears,(tx,ty),colors,w=spec[s]
    body=im.copy();p=painter(body);pieces=_part_polys(s)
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

layers.cache_clear = _prepared.clear

def segment(p,s,a,b,r0,r1,fore):
    v=b-a; L=hypot(v.x(),v.y())
    palette=spec[s][-2]
    p.save();p.translate(a);p.rotate(degrees(atan2(v.y(),v.x()))-90)
    rim=QPainterPath(V(-r0,0))
    rim.cubicTo(-r0,-r0*1.22,r0,-r0*1.22,r0,0)
    rim.cubicTo(r0*.98,L*.34,r1*1.14,L*.69,r1,L)
    rim.quadTo(0,L+(2 if fore else r1),-r1,L)
    rim.cubicTo(-r1*1.12,.71*L,-r0*.88,.45*L,-r0,0)
    g=QLinearGradient(-r1,0,r1,L*.18)
    for u,k in zip((0,.14,.38,.7,1),(2,0,1,0,2)):g.setColorAt(u,C(palette[k]))
    p.setPen(pen(ink,1.2));p.setBrush(g);p.drawPath(rim)
    p.setClipPath(rim)
    if s:
        p.setPen(Qt.NoPen);p.setBrush(C('#56311455'))
        for y in (.13,.6):
            p.drawPath(poly([(-r1,y*L),(r1*.48,y*L+6),(-r1,y*L+3)]))
        if fore:
            p.setPen(pen(palette[3],1.4));p.drawLine(V(-r0*.7,1),V(-r1*.7,L))
            p.setPen(pen('#fff2d6',.8));p.drawLine(V(-r1,L-7),V(r1,L-7))
            p.setBrush(C('#f8dba1'));p.setPen(Qt.NoPen)
            p.drawPath(poly([(0,L*.3),(2,L*.46),(5,L*.5),(2,L*.56),(0,L*.72),(-2,L*.56),(-5,L*.5),(-2,L*.46)]))
    if s==1:
        p.setPen(pen('#d5aaff',1.2));p.drawLine(V(r0*.83,0),V(r1*.9,L))
    p.restore()

def palm(p,spread):
    # Palm in local wrist coordinates, fingers extending along +Y.
    p.setPen(pen(ink,1.12));p.setBrush(C('#ffe1d6'))
    if spread<.12:
        fist=QPainterPath(V(-4,-2))
        fist.cubicTo(-8,2,-12,12,-6,14)
        fist.cubicTo(-1,18,9,15,8,8)
        fist.quadTo(8,4,4,-2);fist.closeSubpath();p.drawPath(fist)
        p.setPen(pen('#bf777c',1))
        for x in (-3,1,5):p.drawLine(V(x,14),V(x+1,11))
        path=QPainterPath(V(-7,6));path.quadTo(-1,12,2,7);p.drawPath(path)
    else:
        path=QPainterPath(V(-4,-2));path.quadTo(-4,2,-8,5)
        path.cubicTo(-15,10,-11,13,-6,10)
        for j,(x,h) in enumerate([(-6,19),(-2,22),(2,21),(6,17)]):
            x*=.86+.46*spread;h=13+(h-13)*spread
            path.cubicTo(x-1.6,h+1,x+1.4,h+2,(-2,2,6,8)[j],11 if j<3 else 9)
        path.quadTo(8,5,4,-2);path.closeSubpath();p.drawPath(path)
        p.setPen(pen('#dc9690',.8));p.drawLine(V(-3,6),V(1,4))

def limb(p,s,side,sh,el,wr,spread,angle,lag):
    palette,w=spec[s][-2:]
    # Rounded silhouette across both bones, narrow wrist exposed at flexion.
    axis=wr-el
    axis/=max(.01,hypot(axis.x(),axis.y()))
    gap=1.7+3.1*(1-soft(.10,.36,spread)) if s else 0
    cuff=wr-axis*gap
    r=w*(1.02-.22*soft(1.7,4.8,gap)) if s else 6.5
    if s:
        p.setPen(pen(ink,11));p.drawLine(cuff,wr+axis*2)
        p.setPen(pen('#ffe1d6',9));p.drawLine(cuff,wr+axis*2)
        segment(p,s,sh,el,w*.94,w*.79,False)
        segment(p,s,el,cuff,w*.78,r,True)
        p.setPen(pen(palette[0],w*1.16))
        p.drawLine(el+(sh-el)*.28,el)
        p.drawLine(el,el+(cuff-el)*.16)
    else:
        arm=QPainterPath(sh)
        arm.lineTo(el+(sh-el)*.32)
        arm.quadTo(el,el+(wr-el)*.32)
        arm.lineTo(wr)
        p.setBrush(Qt.NoBrush)
        for color,width in ((ink,16.5),('#f8b7ac',14.3),('#ffe1d4',12.7)):
            p.setPen(pen(color,width));p.drawPath(arm)
        p.save();p.translate(-1.6,-1.7)
        p.setPen(pen('#affff5ee',5));p.drawPath(arm);p.restore()
    if s in (2,3):
        p.save();p.translate(sh);p.scale(side,1)
        seam=QPainterPath(V(-11,-7));seam.quadTo(-6,-15,7,-12);seam.quadTo(-4,-5,-7,8);seam.closeSubpath()
        p.setPen(pen(ink,1));p.setBrush(C(palette[1]));p.drawPath(seam)
        p.setPen(pen(palette[3],1.6));p.drawLine(V(-8,-5),V(1,-11));p.restore()
    p.save();p.translate(wr);p.rotate(angle);p.scale(side,1);palm(p,spread);p.restore()
    p.save();p.translate(cuff);p.rotate(degrees(atan2(wr.y()-el.y(),wr.x()-el.x()))-90+lag)
    r+=.45
    p.setPen(pen(ink,1.1));p.setBrush(C(palette[3]));p.drawRoundedRect(QRectF(-r,-5,2*r,6),2,2)
    p.setPen(pen('#ffeac1',1));p.drawLine(V(-r+1,-3),V(r-1,-3));p.restore()

def rig(s,n,t,gaze=None,life=None,*,prepared=None):
    # Preflight and wear refresh the atlas. Keep rendering the last valid
    # layers if a resource disappears or fails verification mid-animation.
    im,body,parts,closed = prepared if prepared is not None else (_prepared[s][1] if s in _prepared else layers(s))
    part_rects, closed_rect = _layer_rects(s)
    eyes,arms,ears,(tx,ty),colors,w=spec[s]
    phase=t*2*pi
    a=blank();p=painter(a)
    pulse=gate(0,.18,.8,1,t)
    if life:
        from pet_layers import neck, torso, cheeks
        cx,cy = (eyes[0]+eyes[2])/2, arms[1]-10
        life.joints.clear()
        life.hand_angles.clear()
    for j,(layer,(x,y),angle) in enumerate(zip(parts,[(ears[0][2]-13,ears[0][3]+9),(ears[1][0]+14,ears[1][1]+8),(tx-14,ty+6)],
        [-1,1,1])):
        if j<2:
            u=t-.06*j
            r=angle*((18 if n=='ear_twitch' else 6)*(exp(-((u-.3)/.042)**2)-.55*exp(-((u-.38)/.05)**2))+1.7*sin(phase+j))
        else:r=(16 if n=='tail_glance' else 7)*sin(phase*2-.6)+3*sin(phase)
        p.save()
        if life:
            if j<2:
                neck(p,life,cx,cy)
                r=life.ears[j].x
            else:
                # Leave the root tucked behind the hair. Only the tip swings freely.
                r=life.tail.x*.78
                p.save()
                p.setClipRect(QRectF(0,ty-4,313,22))
                r_root = part_rects[j].intersected(QRect(0,int(ty-4),313,24))
                if not r_root.isEmpty():
                    rf_root = QRectF(r_root)
                    p.drawImage(rf_root,layer,rf_root)
                p.restore()
        pr = part_rects[j]
        p.translate(x,y);p.rotate(r);p.drawImage(QRectF(pr.x()-int(x),pr.y()-int(y),pr.width(),pr.height()),layer,QRectF(pr));p.restore()
    if life:
        torso(p,body,life,cx,cy)
        p.save()
        neck(p,life,cx,cy)
        cheeks(p,life,cx,eyes[1])
    else:
        p.drawImage(0,0,body)
    gx,gy=gaze if gaze is not None else ((-1 if n=='gaze_left' else 1 if n=='gaze_right' else -.85 if n=='tail_glance' else .18*sin(phase))*pulse,.18*sin(phase*2))
    blink=max(gate(.24,.27,.285,.325,t),gate(.7,.73,.75,.79,t)) if n=='blink' else gate(.58,.6,.616,.64,t) if n=='idle' else 0
    rub=gate(.48,.64,.775,.89,t) if n in ('stretch_rub','yawn') else 0
    stretch=gate(.125,.315,.445,.65,t) if n in ('stretch_rub','yawn') else 0


    sip=gate(.30,.425,.645,.75,t) if n=='drink' else 0
    blink=max(blink,rub,stretch,max(1-soft(.025,.105,t),gate(.215,.28,.79,.86,t),gate(.89,.914,.928,.96,t)) if n in ("stretch_rub","yawn") else 0,sip,gate(.18,.32,.64,.84,t) if n=='pat' else 0)
    if n in ('wave','wave_both'):
        blink=gate(.33,.38,.52,.57,t)
    if life:
        if n=="idle":
            blink=life.blink
        elif life.interrupted:
            blink=blink*(1-life.release_mix)+life.blink*life.release_mix
        if life.mood=="relieved" and life.mood_left>1.23:
            blink=1
    if blink>.5:
        p.save()
        path=QPainterPath();path.addEllipse(QRectF(eyes[0]-19,eyes[1]-27,78,48))
        p.setClipPath(path)
        ox=[0,6,0,4][s]
        src=QRectF(closed_rect.x()-ox,closed_rect.y(),closed_rect.width(),closed_rect.height()).intersected(QRectF(0,0,313,313))
        if not src.isEmpty():
            p.drawImage(src.translated(ox,0),closed,src)
        p.restore()
    else:
        for x,y in (eyes[:2],eyes[2:]):
            p.save()
            path=QPainterPath();path.addEllipse(QRectF(x-10,y-8,20,16));p.setClipPath(path)
            p.fillPath(path,C('#fff4f1'))
            p.drawImage(QRectF(x-9+gx*2.4,y-9+gy*1.7,18,18),im,QRectF(x-9,y-9,18,18))
            p.restore()
    center=(eyes[0]+eyes[2])/2
    mouth=(117,120,132,120)[s]
    center=(164,179,169,176)[s]
    pickup=gate(.04,.18,.855,.985,t) if n=='drink' else 0
    cup=gate(.18,.30,.75,.855,t) if n=='drink' else 0

    if n in ('stretch_rub','yawn'):
        opening=gate(.22,.35,.43,.56,t)
        if opening>0:
            p.save();p.setOpacity(soft(0,.4,opening)*(1-life.release_mix if life else 1));p.setPen(Qt.NoPen)
            p.setBrush(C('#ffe1d8'));p.drawEllipse(V(center,mouth),10,8)
            p.setBrush(C('#943651'));p.drawEllipse(V(center,mouth),5,3+4*opening)
            p.setBrush(C('#fb8996'));p.drawEllipse(V(center,mouth+3*opening),3,2)
            p.restore()
    cupy=mouth+58-11*cup-15*sip
    if n=='drink' and pickup:
        p.save();p.setOpacity(pickup*(1-life.release_mix if life else 1));p.setPen(Qt.NoPen)
        p.setBrush(C('#ffe1d8'));p.drawEllipse(V(center,mouth),10,8)
        p.setBrush(C('#aa465e'));p.drawEllipse(V(center,mouth),4.4-1.6*sip,2.1+.6*sip)
        p.restore()
    if life:
        if life.mood=="startled" and not pickup:
            p.setBrush(C('#983355'));p.setPen(Qt.NoPen)
            p.drawEllipse(V(center,mouth),3.1,3.7)
        face=p.worldTransform()
        p.restore()
        if pickup:
            lip=face.map(V(center,mouth))
            center=lip.x()
            cupy+=lip.y()-mouth
            life.contact=(lip,V(center,cupy-32))
    for j,side in enumerate((-1,1)):
        sh=V(*arms[j*2:j*2+2]);u=t-.026*j
        wave=gate(.035,.225,.755,.965,u) if n=='wave_both' or (n=='wave' and j) else 0
        shy=gate(.08,.30,.71,.95,u) if n=='shy' else 0
        def vec(deg,L):
            return V(side*L*sin(radians(deg)),L*cos(radians(deg)))
        beat=phase*3-.85*j+.20*sin(phase*2)
        lift=gate(.01,.21,.76,.97,u) if n=="wave_both" or (n=="wave" and j) else 0
        sh+=V(side*1.8*lift,-4*lift-5*stretch)
        # Forearm leads the greeting, upper arm settles before the hand.
        fold=gate(.04,.18,.79,.97,u) if n=="wave_both" or (n=="wave" and j) else 0
        upper=18+2*sin(phase)+lift*(44+5*sin(beat-.65))+stretch*(108+4*side)
        lower=44+fold*(119+15*sin(beat))+stretch*(137+5*side)
        if life:
            # Wrist and elbow share a fixed-length chain; gravity lags the shoulder.
            sh+=V(.32*life.spine.x,side*.38*life.spine.x-.8*life.breath)
            free=(1-max(wave,stretch,shy,rub,pickup))
            struggle=sin((life.clock-life.grab_time)*9+j*2.3)
            upper+=free*(life.sleeve.x*.7+life.reach.x*(38+16*struggle))
            lower+=free*(life.sleeve.x+life.reach.x*(44+21*struggle))
        el=sh+vec(upper,30)
        wr=el+vec(lower,32)
        angle=-side*(lower+wave*(9+19*sin(beat-.6)))
        spread=.30+.68*wave+.47*stretch
        def pose(dest,bend,factor,rot,openness):
            nonlocal el,wr,angle,spread
            # Rotate through the outside arc; straight lerp can invert the wrist at half travel.
            before=wr-el
            after=dest-bend
            start=atan2(before.x()*side,before.y())
            end=atan2(after.x()*side,after.y())
            if rot*side<0 and end<0 and not (rub and t>.775):end+=2*pi
            if start < -pi/2:start+=2*pi
            length=(1-factor)*hypot(before.x(),before.y())+factor*hypot(after.x(),after.y())
            el=el*(1-factor)+bend*factor
            wr=el+vec(degrees(start+(end-start)*factor),length)
            if rub and t>.775:rot-=360
            angle+=(rot-angle)*factor
            spread+=(openness-spread)*factor
        if not j:
            # Follow the descent straight into the cheek instead of sweeping out again.
            if life and rub:
                # Settle the forearm while the cheek target takes over; never switch
                # its reference angle in one tick at the end of the stretch.
                settle=soft(.46,.51,t)*(1-soft(.60,.66,t))
                wr=el+vec(lower+(176-lower)*settle,32)
                angle+=(176-angle)*settle
            elif rub and stretch:
                wr=el+vec(176,32)
                angle=176
            cheek=V(eyes[0]-4+3*sin(phase*10),eyes[1]+15+2*sin(phase*8))
            pose(face.map(cheek) if life else cheek,sh+V(-17,18),rub,158+6*sin(phase*10),.05)
        shy_target=V(center+side*25,eyes[1]+26)
        pose(face.map(shy_target) if life else shy_target,sh+V(side*15,17),shy,-side*190,.15)
        if pickup:
            bend=sh+V(side*(10+4*sip),30-5*sip)
            dest=V(center+side*22,cupy+4)
            pose(dest,bend,pickup,side*93,.09)
        lag=side*4*sin(beat-.6)*wave
        if life:
            lag+=side*life.sleeve.x
            mix=life.release_mix
            if mix:
                # Interpolate joint angles, not screen coordinates or two hand images.
                def turn(a,b):
                    return a+((b-a+180)%360-180)*mix
                def blend_bone(v,target,length):
                    a=degrees(atan2(v.x()*side,v.y()))
                    return vec(turn(a,target),hypot(v.x(),v.y())*(1-mix)+length*mix)
                upper_target=18+2*sin(phase)+life.sleeve.x*.7+life.reach.x*(38+16*struggle)
                fore_target=44+life.sleeve.x+life.reach.x*(44+21*struggle)
                forearm=blend_bone(wr-el,fore_target,32)
                humerus=blend_bone(el-sh,upper_target,30)
                sh-=V(side*1.8*lift,-4*lift-5*stretch)*mix
                el=sh+humerus
                wr=el+forearm
                angle=turn(angle,-side*fore_target)
                spread+=(.30-spread)*mix
            life.hand_angles.append(angle)
            life.joints.append((sh,el,wr))
        limb(p,s,side,sh,el,wr,spread,angle,lag)
    if pickup>.001:
        p.save();p.setOpacity(soft(.05,.67,pickup)*(1-soft(0,.18,life.release_mix) if life else 1));p.translate(center,cupy)
        p.setPen(pen('#562640',3));p.drawLine(V(0,-16),V(0,-32))
        p.setPen(pen('#ffc6cc',2));p.drawLine(V(0,-16),V(0,-32))
        g=QLinearGradient(-19,0,19,0)
        for at,c in [(0,colors[3]),(.32,'#fffdee'),(.64,'#fff3f1'),(1,colors[3])]:g.setColorAt(at,C(c))
        p.setPen(pen(ink,1.4));p.setBrush(g)
        p.drawPath(poly([(-18,-18),(18,-18),(13,20),(-13,20)]))
        p.setBrush(C(colors[3]));p.drawRoundedRect(QRectF(-20,-21,40,6),3,3)
        p.setPen(pen('#ffefce',1));p.drawLine(V(-17,-19),V(16,-19))
        for i,c in enumerate(['#ff8080','#ffc048','#68cfb4','#59a5ff']):
            p.setPen(pen(c,2));p.drawArc(QRectF(-10+i*2,-6+i*2,20-i*4,20-i*4),0,180*16)
        p.setOpacity(soft(.81,1,pickup))
        for side in (-1,1):
            p.save();p.scale(side,1)
            p.setBrush(C('#ffe2d8'));p.setPen(pen(ink,1))
            grip=QPainterPath(V(22,1));grip.cubicTo(17,-4,9,-4,10,2)
            grip.quadTo(8,5,11,7);grip.quadTo(9,14,21,10)
            p.drawPath(grip);p.setPen(pen('#cc8580',.9))
            for y in (2,6):
                line=QPainterPath(V(11,y))
                line.quadTo(14,y+2.2,18,y+.6)
                p.drawPath(line)
            p.restore()
        p.restore()
    p.end()
    return a






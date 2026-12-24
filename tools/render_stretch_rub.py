"""Render the RC2 stretch into the approved rubbing pose without an idle cut."""
import sys
from pathlib import Path
from math import pi, sin, cos
sys.dont_write_bytecode = True
source, output = map(Path, sys.argv[1:3])
sys.path.insert(0, str(source.resolve()))
import motion_study as rig
import encode
import review

original = rig.render
duration = 7.6
# The original 4.8s stretch opens wide at ~1s, holds overhead at 2.1-2.7s.
# Bring the wrists straight down from there. All angles use the new shoulder pivots.
def draw(t):
    im = rig.surface(720,720)
    p = rig.start(im)
    envelope = rig.env(t,0,.5,7.04,duration)
    high = rig.env(t,.42,1.98,2.64,4.25)
    sleepy = rig.env(t,3.34,4.33,6.44,7.25)
    breath = envelope*sin(2*pi*t/2.6)
    dy = -2.35*breath-9*high+sleepy*(8+2.4*sin(5.7*(t-3)))
    tilt = .24*breath+1.1*high*sin(2.9*t)+sleepy*1.5*sin(3.45*(t-3))
    p.translate(398,645+dy)
    p.rotate(tilt)
    p.translate(-398,-645)
    eyes = max(rig.blink(t,[.42]), rig.env(t,.91,1.54,6.53,7.18))
    rig.upper_body(p,eyes,4 if 3.9<t<6.85 else None,envelope*.5)
    arms=[]
    for k in (-1,1):
        q = t-(.14 if k>0 else 0)
        sx,sy = (355,305) if k<0 else (442,306)
        rest = 151 if k<0 else 153
        if q < 4.28:
            # Unwrapped forearm angle passes through zero instead of rotating a full turn.
            anchors=[(0,rest,131,125),(.27,rest+4,138,133),(.88,123,86,95),
                     (1.31,102,40,47),(1.81,79,6,8),(2.18,65,-8,-14),
                     (2.64,68,-9,-14),(3.02,76,-15,-13),(3.44,88,-28,-17),
                     (3.84,95,-43,-22),(4.28,96,-48,-22)]
            u,v,h=rig.pose(q,anchors)
            delayed=rig.pose(q-.105,anchors)[1]
            lift=rig.env(q,.67,2.04,2.72,4.13)
            sy-=6*lift
            drift=(delayed-v)*.5+lift*3*sin(4*q)
            view='side' if 68<v<113 else 'turn' if v>28 or q>3.05 else 'front'
            if q>3.46:view='palm'
            if q>3.76:view='fist'
            if q>3.38:
                weight=rig.ramp(q,3.38,4.28)
                target=rig.point_arm(k,sx,sy,sx+k*47,310,
                                     359 if k<0 else 444,264 if k<0 else 256)
                u,v,al,bl=[rig.mix(a,b,weight) for a,b in zip((u,v+360,68,71),target)]
                drift=rig.mix(drift,7*sin((q-3)*6),weight)
            else:
                al,bl=68,71
            arms.append(rig.arm(k,sx,sy,u,v,h,view,drift,al,bl))
        else:
            q-=3
            a=rig.env(q,.31,1.28,3.2,4.28)
            phase=2*pi*(q-1.39)*1.46+(pi if k>0 else 0)
            rub=rig.env(q,1.28,1.57,3.08,3.44)
            wx=(359 if k<0 else 444)+5.3*sin(phase)*rub
            wy=(264 if k<0 else 256)+3.5*cos(phase)*rub
            ex=sx+k*(47+2*rub*sin(phase));ey=310+2*rub*cos(phase)
            u,v,al,bl=rig.move_arm(k,a,rig.point_arm(k,sx,sy,ex,ey,wx,wy))
            h=rig.mix(v-6,338+6*rub*sin(phase),rig.ease((a-.69)/.31))
            arms.append(rig.arm(k,sx,sy,u,v,h,rig.reach_view(a,'fist'),7*sin(q*6)*a+3*rub*cos(phase),al,bl))
    rig.paint_arms(p,arms)
    p.end()
    return im

output.mkdir(exist_ok=True,parents=True)
if __name__=='__main__':
    assert draw(0)==draw(duration)==original('rub',0)
    encode.OUT=review.OUT=output
    encode.render=lambda name,t:draw(t)
    rig.CLIPS['rub']=(duration,'伸懒腰揉眼睛')
    encode.encode('rub')
    encode.check('rub')
    review.moments['rub']=2.24
    stills=review.film('rub')
    sheet=rig.surface(7*180,2*180)
    painter=rig.start(sheet)
    for i,im in enumerate(stills):
        painter.drawImage(i%7*180,i//7*180,im.scaled(180,180,rig.Qt.IgnoreAspectRatio,rig.Qt.SmoothTransformation))
    painter.end()
    assert sheet.save(str(output/'combined.png'))

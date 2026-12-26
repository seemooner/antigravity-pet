"""Reproduce Carbon handoff and reversal checks in model space."""
import math,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from preview_model import *
results={}
for key in STYLES:
    stats={}
    for name,phase in (("stretch_rub",.34),("drink",.51),("wave_both",.38),("shy",.47),("stretch_rub",.71)):
        life=Life()
        duration=BASE.tracks[name].ends[-1]/1000
        sample(key,name,phase,life)
        prev=[a[2] for a in life.joints]
        life.grab(True)
        peak=0
        for i in range(1,32):
            life.advance(1/60,(140,-60),300)
            sample(key,name,phase+i/60/duration,life)
            for old,(_,_,new) in zip(prev,life.joints):
                peak=max(peak,math.hypot((new-old).x(),(new-old).y()))
            prev=[a[2] for a in life.joints]
        stats[name+str(phase)]=round(peak,3)
    life=Life()
    angles=[]
    for i in range(41):
        life.advance(.0076,(120,-20))
        sample(key,"stretch_rub",.63+i*.001,life)
        angles.append(life.hand_angles[0])
    stats["left_angle_step_deg"]=round(max(abs((a-b+180)%360-180) for a,b in zip(angles,angles[1:])),3)
    results[key]=stats
print(results)
(ROOT/"v20/interrupt.json").write_text(json.dumps(results,indent=2),"utf8")
assert all(d["left_angle_step_deg"]<4 and max(d.values())<12 for d in results.values())
# Observe the actual legacy limb call, after all pose constraints.
from unittest.mock import patch
from tools import rig_v19_r5 as legacy
draw_limb=legacy.limb
angles=[]
def record(*args):
    if args[2]==-1:
        angles.append(args[7])
    return draw_limb(*args)
baseline={}
with patch.object(legacy,"limb",record):
    for key in STYLES:
        angles.clear()
        for i in range(41):
            sample(key,"stretch_rub",.63+i*.001,None)
        baseline[key]=round(max(abs((a-b+180)%360-180) for a,b in zip(angles,angles[1:])),4)
assert max(baseline.values())<4
l=Life()
l.grab(True)
l.advance(.4)
before=(l.swing.v,l.grab_time,l.interrupt_time)
l.grab(True)
assert before==(l.swing.v,l.grab_time,l.interrupt_time)
print("Legacy post-constraint angles",baseline,"duplicate grab PASS")
(ROOT/"v20/baseline.json").write_text(json.dumps(baseline,indent=2),"utf8")

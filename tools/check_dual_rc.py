"""Frozen RC Windows drag regression. Run only with permission to move the pointer."""
import ctypes as c
from ctypes.wintypes import POINT,RECT,HWND
import json,os,subprocess,sys,time
from pathlib import Path
from check_instance import wait_for,close

u=c.windll.user32
u.SetProcessDpiAwarenessContext(c.c_void_p(-4))
u.WindowFromPoint.restype=HWND
cli=Path(os.environ["APPDATA"])/"npm/node_modules/agent-desktop/bin/agent-desktop-win32-x64.exe"
def agent(*args):
    r=json.loads(subprocess.check_output([str(cli),*args],timeout=15))
    if not r["ok"]: raise RuntimeError(r["error"])
    return r["data"]
def bounds(hwnd):
    r=RECT()
    assert u.GetWindowRect(HWND(hwnd),c.byref(r))
    return [r.left,r.top,r.right,r.bottom]
def center(rect):
    x,y,r,b=rect
    return (x+r)//2,(y+b)//2
def test(exe,root,costume=None):
    screens=sorted(agent("list-displays"),key=lambda x:x["bounds"]["x"])
    assert len(screens)==2 and screens[0]["scale"]!=screens[1]["scale"]
    a,b=[x["bounds"] for x in screens]
    seam=int(b["x"])
    assert a["x"]+a["width"]==seam and min(a["width"],b["width"])>1000
    y=int((max(a["y"],b["y"])+min(a["y"]+a["height"],b["y"]+b["height"]))/2)
    root.mkdir(parents=True,exist_ok=False)
    (root/"screens.json").write_text(json.dumps(screens))
    pt=POINT()
    u.GetCursorPos(c.byref(pt))
    log=root/"diagnostics.jsonl"
    if costume:
        (root/"settings.ini").write_text(f"[appearance]\ncostume={costume}\n","ascii")
    proc=subprocess.Popen([str(exe),"--demo-quota","--preferences",str(root/"settings.ini"),
                          "--trace",str(root/"trace.jsonl"),"--diagnostics",str(log)])
    try:
        wait_for(log,"window_ready")
        time.sleep(.8)
        found=[]
        @c.WINFUNCTYPE(c.c_bool,HWND,c.c_void_p)
        def visit(hwnd,_):
            owner=c.c_ulong()
            u.GetWindowThreadProcessId(HWND(hwnd),c.byref(owner))
            if owner.value==proc.pid and u.IsWindowVisible(HWND(hwnd)):
                title=c.create_unicode_buffer(180)
                u.GetWindowTextW(HWND(hwnd),title,180)
                if title.value.startswith("Antigravity 猫娘桌宠 V"):found.append(hwnd)
            return True
        u.EnumWindows(visit,0)
        hwnd,=found
        initial=center(bounds(hwnd))[0]>=seam
        moves=[]
        for i in range(3 if costume else 20):
            for right in (not initial,initial):
                moves.append((seam+(690 if right else -630),y+(i%5-2)*35,(220,390,610)[i%3]))
        moves.extend([(seam-5,y-90,550),(seam+5,y+90,550)])
        for i,(tx,ty,ms) in enumerate(moves):
            x0,y0=center(bounds(hwnd))
            if u.WindowFromPoint(POINT(x0,y0))!=hwnd: raise RuntimeError("Target obscured")
            agent("mouse-move","--headed",f"--xy={x0},{y0}")
            time.sleep(.12)
            current=POINT()
            if not u.GetCursorPos(c.byref(current)) or (current.x,current.y)!=(x0,y0):
                raise RuntimeError("Pointer moved before press")
            if u.WindowFromPoint(current)!=hwnd:
                raise RuntimeError("Target changed before press")
            agent("drag","--headed",f"--from-xy={x0},{y0}",f"--to-xy={tx},{ty}","--duration",str(ms),"--drop-delay","80")
            time.sleep(.4 if i>=len(moves)-2 else .19)
            box=bounds(hwnd)
            x,y1=center(box)
            size=round(256*screens[int(tx>=seam)]["scale"])
            err=max(abs(tx-x),abs(ty-y1))
            row=dict(start=[x0,y0],target=[tx,ty],rect=box,error_px=err,ms=ms,size=size)
            with (root/"cross.jsonl").open("a") as f:print(json.dumps(row),file=f)
            if err>2 or box[2]-box[0]!=size or box[3]-box[1]!=size:raise AssertionError(row)
        time.sleep(1)
        trace=[json.loads(line) for line in (root/"trace.jsonl").read_text("utf8").splitlines()]
        gestures=lambda key:[e["gesture"] for e in trace if e["event"]==key]
        assert len(gestures("press"))==len(moves) and gestures("press")==gestures("release")
        assert not any(e["event"]=="dock_phase" for e in trace)
        print("PASS",costume,len(moves),"paired drags, no false docking")
    finally:
        if proc.poll() is None and log.exists():
            close(log)
            proc.wait(10)
        agent("mouse-move","--headed",f"--xy={pt.x},{pt.y}")
if __name__=="__main__":
    exe, folder = (Path(arg).resolve() for arg in sys.argv[1:3])
    if "--wardrobe" in sys.argv:
        for costume in ("original","rainbow","carbon","volt","soda"):
            test(exe,folder/costume,costume)
    else:
        test(exe,folder)

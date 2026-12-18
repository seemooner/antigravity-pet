"""Verify singleton behavior using only a disposable preferences profile."""
import json
from pathlib import Path
import subprocess
import sys
import time
import ctypes


def wait_for(log, event):
    end = time.monotonic()+16
    while time.monotonic()<end:
        if log.exists() and any(json.loads(line)["event"] == event
                                for line in log.read_text("utf8").splitlines() if line.endswith("}")):
            return
        time.sleep(.08)
    raise AssertionError(event)


def close(log):
    pid = next(json.loads(line)["pid"] for line in log.read_text("utf8").splitlines()
               if json.loads(line)["event"] == "window_ready")
    user = ctypes.windll.user32
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(hwnd, _):
        owner = ctypes.c_ulong()
        user.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(ctypes.c_void_p(hwnd)):
            title = ctypes.create_unicode_buffer(128)
            user.GetWindowTextW(ctypes.c_void_p(hwnd),title,128)
            if title.value.startswith("Antigravity 猫娘桌宠 V"):
                user.PostMessageW(ctypes.c_void_p(hwnd),0x10,0,0)
        return True
    user.EnumWindows(visit,0)


def run():
    target, folder = map(Path,sys.argv[1:3])
    folder.mkdir(exist_ok=False,parents=True)
    base = ([sys.executable,str(target),sys.argv[3]] if target.suffix==".py" else [str(target)])
    def cmd(profile, log):
        return base+["--demo-quota","--preferences",str(folder/profile),"--diagnostics",str(folder/log)]
    (folder/"a.ini").write_text("[system]\nstart_hidden=true\n", "ascii")
    first = subprocess.Popen(cmd("a.ini","first.log"))
    other = None
    try:
        wait_for(folder/"first.log","window_ready")
        ready = next(json.loads(line) for line in (folder/"first.log").read_text("utf8").splitlines()
                     if json.loads(line)["event"] == "window_ready")
        assert not ready["visible"] and ready["tray"]
        second = subprocess.run(cmd("a.ini","second.log"),timeout=12,check=True)
        wait_for(folder/"second.log","already_running")
        wait_for(folder/"first.log","reactivated")
        assert first.poll() is None
        other = subprocess.Popen(cmd("b.ini","other.log"))
        wait_for(folder/"other.log","window_ready")
        assert other.poll() is None and first.poll() is None
    finally:
        for proc, name in ((first,"first.log"),(other,"other.log")):
            if proc and proc.poll() is None:
                close(folder/name)
                assert proc.wait(timeout=8)==0
    (folder/"a.ini").write_text("[system]\nstart_hidden=false\n", "ascii")
    third = subprocess.Popen(cmd("a.ini","restart.log"))
    try:
        wait_for(folder/"restart.log","window_ready")
    finally:
        close(folder/"restart.log")
        assert third.wait(timeout=8)==0
    print("PASS duplicate activation, profile isolation, clean exit and relaunch")


if __name__=="__main__":
    run()

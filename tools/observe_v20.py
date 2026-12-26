"""Observe the installed binary without modifying its release build."""
import ctypes as c
import json
from pathlib import Path
import subprocess
import sys
import time

def run(root):
    exe = root/"installed/2.0.0-local/AntigravityPet.exe"
    folder = root/"repeat"
    folder.mkdir()
    gui = c.WinDLL("user32", use_last_error=True).GetGuiResources
    gui.argtypes = [c.c_void_p, c.c_uint]
    gui.restype = c.c_uint
    with (folder/"gui.jsonl").open("x") as log, subprocess.Popen([
            str(exe), "--demo-quota", "--preferences", "trial.ini", "--quota-history",
            "history.json", "--diagnostics", "trial-log.jsonl", "--wardrobe-trial", "trial", "--trial-seconds", "3600"],
            cwd=folder, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        while proc.poll() is None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                gdi, user = [gui(int(proc._handle), flag) for flag in (0, 1)]
                if proc.poll() is None:
                    print(json.dumps(dict(pid=proc.pid, time=time.time(), gdi=gdi, user=user)),
                          file=log, flush=True)
        return proc.returncode

if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1]).resolve()))

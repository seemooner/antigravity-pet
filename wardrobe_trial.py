"""Isolated native two-hour wardrobe trial with progress and a bounded end."""
import ctypes as c
from ctypes import wintypes
from collections import Counter
from datetime import datetime
import json
import os
from statistics import median
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from playback_check import wait
from wardrobe import COSTUMES, wear



class Counters(c.Structure):
    _fields_ = [("cb", c.c_uint32), ("faults", c.c_uint32)] + [
        (key, c.c_size_t) for key in ("peak_ws", "ws", "peak_paged", "paged",
        "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile", "private")]


_GUI_RESOURCES_API = None


def _gui_resources_api():
    global _GUI_RESOURCES_API
    if _GUI_RESOURCES_API is None:
        api = c.WinDLL("user32", use_last_error=True).GetGuiResources
        api.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        api.restype = wintypes.DWORD
        _GUI_RESOURCES_API = api
    return _GUI_RESOURCES_API


def gui_resource(process, kind):
    api = _gui_resources_api()
    c.set_last_error(0)
    count = api(process, kind)
    return None if count == 0 and c.get_last_error() else count


def gui_summary(samples, key):
    values = [s[key] for s in samples if s[key] is not None]
    return dict(valid=len(values), missing=len(samples)-len(values),
                peak=max(values, default=None), window_overlap=len(values) < 60,
                first30=median(values[:30]) if values else None,
                last30=median(values[-30:]) if values else None)


def memory():
    process = c.c_void_p(-1)
    counters = Counters()
    counters.cb = c.sizeof(counters)
    handles = c.c_uint32()
    if not c.windll.psapi.GetProcessMemoryInfo(process, c.byref(counters), counters.cb):
        raise c.WinError()
    if not c.windll.kernel32.GetProcessHandleCount(process, c.byref(handles)):
        raise c.WinError()
    return dict(ws=round(counters.ws/2**20, 3), private=round(counters.private/2**20, 3),
                peak_ws=round(counters.peak_ws/2**20, 3), handles=handles.value,
                gdi=gui_resource(process, 0), user=gui_resource(process, 1))


def run(pet, folder, *, seconds=7200):
    folder.mkdir(exist_ok=False)
    app = QApplication.instance()
    app.setQuitOnLastWindowClosed(False)
    pet.controls.fullscreen_timer.stop()
    pet.ambient_enabled = False
    pet.setAttribute(Qt.WA_ShowWithoutActivating)
    pet.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    pet.setWindowFlag(Qt.WindowTransparentForInput)
    pet.setWindowFlag(Qt.WindowStaysOnTopHint, False)
    area = app.primaryScreen().availableGeometry()
    pet.move(area.left()+12,area.bottom()-pet.height()-12)
    pet.show()
    actions = ("wave_both","stretch_rub","drink","desk","wave","happy","shy")
    samples = []
    started = time.monotonic()
    last = started
    elapsed = 0.
    swaps = 0
    completed = 0
    try:
        with (folder/"samples.jsonl").open("x",encoding="utf8") as log:
            while elapsed < seconds and not pet.closing:
                key = COSTUMES[swaps % len(COSTUMES)]
                if not wear(pet,key,True):
                    raise RuntimeError(key)
                swaps += 1
                wait(800)
                if pet.closing:
                    break
                action = actions[(swaps-1) % len(actions)]
                if pet.start_interaction(action,manual=False) is None:
                    raise RuntimeError("action rejected: "+action)
                wait(1300)
                if pet.closing:
                    break
                if not pet.presented or pet.presented[0] != action:
                    raise RuntimeError("missing pose: "+action)
                wait(8000)
                if pet.closing:
                    break
                if not pet.presented or pet.presented[0] != "idle":
                    raise RuntimeError("idle return: "+action)
                completed += 1
                now = time.monotonic()
                elapsed += min(10.5,now-last)
                last = now
                record = dict(timestamp=datetime.now().isoformat(),pid=os.getpid(),
                              seconds=round(elapsed,2),costume=key,action=action,
                              cycles=completed,
                              widgets=dict(Counter(type(w).__name__ for w in app.allWidgets())),
                              screens=[(s.geometry().width(), s.geometry().height(), s.devicePixelRatio())
                                       for s in app.screens()],
                              windows=len(app.allWindows()), **memory())
                samples.append(record)
                print(json.dumps(record),file=log,flush=True)
    finally:
        summary = dict(requested_seconds=seconds, complete=elapsed>=seconds and completed==swaps,
                       seconds=elapsed,cycles=completed,pid=os.getpid())
        for key in ("gdi", "user"):
            summary[key] = gui_summary(samples, key)
        if samples:
            for k in ("private","ws","handles"):
                values = [s[k] for s in samples]
                summary[k] = dict(peak=max(values),first30=median(values[:30]),
                                  last30=median(values[-30:]))
        (folder/"summary.json").write_text(json.dumps(summary,indent=2),"utf8")
        if not pet.closing:
            pet.close()
    return 0 if summary["complete"] else 1

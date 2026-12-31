"""Thread hotkeys. Only the normal desktop instance installs a native filter."""
import ctypes as ct
from ctypes import wintypes as win
from itertools import cycle
import logging

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
from PySide6.QtWidgets import QApplication

LABELS = {"toggle_visibility": "显示 / 隐藏", "find_pet": "找回桌宠",
          "focus_toggle": "切换专注", "open_chat": "猫娘闲聊"}
DEFAULTS = dict(zip(LABELS, ("Ctrl+Alt+Shift+" + key for key in "PFTC")))
MODS = {"Ctrl": 2, "Alt": 1, "Shift": 4}
KEYS = {key: ord(key) for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
KEYS.update({f"F{i}": 111 + i for i in range(1, 12)}, Space=32)
_IDS = cycle(range(0x4100, 0xC000))


def parse(combo):
    if not isinstance(combo, str):
        raise ValueError("无效的快捷键")
    *mods, key = [part.strip().title() for part in combo.split("+")]
    if (key not in KEYS or len(mods) < 2 or len(set(mods)) != len(mods)
            or not set(mods) <= MODS.keys()):
        raise ValueError("请使用至少两个修饰键 Ctrl、Alt、Shift，加字母、数字、F1–F11 或空格")
    return ("+".join([m for m in MODS if m in mods] + [key]),
            sum(MODS[m] for m in mods), KEYS[key])


def normalize(bindings):
    if not isinstance(bindings, dict) or bindings.keys() != LABELS.keys():
        raise ValueError("热键配置不完整")
    result = {}
    for name, combo in bindings.items():
        value = "" if combo == "" else parse(combo)[0]
        if value and value in result.values():
            raise ValueError(f"快捷键重复 {value}")
        result[name] = value
    return result


class MSG(ct.Structure):
    _fields_ = [("hwnd", win.HWND), ("message", win.UINT), ("wParam", win.WPARAM),
                ("lParam", win.LPARAM), ("time", win.DWORD), ("pt", win.POINT)]


class Windows:
    def __init__(self):
        user = ct.WinDLL("user32", use_last_error=True)
        self.register = user.RegisterHotKey
        self.register.argtypes = [win.HWND, ct.c_int, ct.c_uint, ct.c_uint]
        self.register.restype = win.BOOL
        self.unregister = user.UnregisterHotKey
        self.unregister.argtypes = [win.HWND, ct.c_int]
        self.unregister.restype = win.BOOL

    def bind(self, ident, mods, vk):
        if not self.register(None, ident, mods | 0x4000, vk):
            return ct.get_last_error() or -1

    def release(self, ident):
        if not self.unregister(None, ident):
            return ct.get_last_error() or -1


class HotkeyManager(QAbstractNativeEventFilter):
    def __init__(self, controls, backend=None):
        super().__init__()
        self.controls = controls
        self.backend = backend or Windows()
        self.active = {}
        self.conflicts = {}
        self.ids = {}
        self.generation = 0
        self.recording = self.closed = False
        self.app = QApplication.instance()
        self.app.installNativeEventFilter(self)

    def _sync(self, target):
        self.generation += 1
        self.conflicts = {}
        # Keep failed releases tracked, but never dispatch a retired binding.
        for ident, (name, combo, _) in list(self.ids.items()):
            if target.get(name) == combo:
                self.active[name] = combo
                continue
            self.active.pop(name, None)
            error = self.backend.release(ident)
            if error:
                self.conflicts[name] = f"注销 {combo} 失败 ({error})"
            else:
                del self.ids[ident]
        for name, combo in target.items():
            if name in self.active or name in self.conflicts:
                continue
            _, mods, vk = parse(combo)
            ident = next(_IDS)
            while ident in self.ids:
                ident = next(_IDS)
            error = self.backend.bind(ident, mods, vk)
            if error:
                self.conflicts[name] = f"{combo} 注册失败 ({error})"
            else:
                self.ids[ident] = name, combo, (vk << 16) | mods
                self.active[name] = combo
        return "，".join(f"{LABELS[n]} {e}" for n, e in self.conflicts.items())

    def snapshot(self):
        return self.active.copy(), self.conflicts.copy()

    def restore(self, snapshot):
        active, conflicts = snapshot
        error = self._sync(active)
        self.conflicts = {**conflicts, **self.conflicts}
        return error

    def apply(self, enabled, bindings, *, startup=False):
        target = {n: c for n, c in normalize(bindings).items() if enabled and c}
        if self.closed or self.recording:
            return "热键暂不可用"
        if target == self.active and not self.conflicts:
            return ""
        old = self.snapshot()
        error = self._sync(target)
        if error and not startup:
            failed = self.restore(old)
            if failed:
                error += "。恢复失败 " + failed
        return error

    def record(self, on):
        if self.closed or on == self.recording:
            return ""
        self.recording = on
        if on:
            self.previous = self.snapshot()
            return self._sync({})
        return self.restore(self.previous)

    def close(self):
        if not self.closed:
            self.closed = True
            self.app.removeNativeEventFilter(self)
        if not self.ids:
            return ""
        error = self._sync({})
        if error:
            logging.error("%s", error)
        return error

    def _phase(self, name):
        c = self.controls
        if self.closed or self.recording or c.pet.closing or self.app.activeModalWidget():
            return None
        yielded = c.fullscreen_controller.yielded
        if yielded:
            if name != "focus_toggle":
                return None
        elif not c.pet.isVisible() and name not in ("toggle_visibility", "find_pet"):
            return None
        stage = c.focus_stage() if name == "focus_toggle" else None
        return self.generation, c.restore_generation, yielded, c.pet.isVisible(), c.pet.isMinimized(), stage

    def _deliver(self, name, phase):
        if phase == self._phase(name):
            self.controls.trigger_hotkey(name)

    def nativeEventFilter(self, event_type, message):
        # A Shiboken VoidPtr may be falsey even when its address is valid.
        if bytes(event_type) not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False
        if message is None or not int(message):
            return False
        msg = MSG.from_address(int(message))
        if msg.hwnd or msg.message != 0x0312 or msg.wParam not in self.ids:
            return False
        name, combo, param = self.ids[msg.wParam]
        if msg.lParam != param:
            return False
        phase = self._phase(name)
        if phase is not None and self.active.get(name) == combo:
            QTimer.singleShot(0, lambda: self._deliver(name, phase))
        return True

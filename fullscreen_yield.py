"""Detect fullscreen applications on the pet's monitor and coordinate yield/restore."""
from dataclasses import dataclass
from functools import lru_cache
import os
import sys

SHELL_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
    "NotifyIconOverflowWindow",
    "TaskListThumbnailWnd",
})


def should_yield_for_foreground(
    window_rect: tuple[int, int, int, int],
    monitor_rect: tuple[int, int, int, int],
    *,
    class_name: str,
    owner_pid: int,
    self_pid: int,
    same_monitor: bool,
) -> bool:
    """Return True when a visible foreground window covers the pet's monitor."""
    if not same_monitor or owner_pid == self_pid or class_name in SHELL_CLASSES:
        return False
    ml, mt, mr, mb = monitor_rect
    if mr <= ml or mb <= mt:
        return False
    wl, wt, wr, wb = window_rect
    return wl <= ml + 2 and wt <= mt + 2 and wr >= mr - 2 and wb >= mb - 2


@dataclass
class FullscreenYieldController:
    """Track automatic fullscreen yield without overriding explicit user hide."""
    enabled: bool = True
    user_hidden: bool = False
    yielded: bool = False

    def set_enabled(self, enabled: bool) -> str | None:
        self.enabled = bool(enabled)
        if not self.enabled and self.yielded and not self.user_hidden:
            self.yielded = False
            return "show"
        return None

    def set_user_hidden(self, hidden: bool) -> None:
        self.user_hidden = bool(hidden)
        self.yielded = False

    def update(self, is_fullscreen: bool, *, busy_dragging: bool = False) -> str | None:
        if self.user_hidden or busy_dragging:
            return None
        if not self.enabled:
            if self.yielded:
                self.yielded = False
                return "show"
            return None
        if is_fullscreen and not self.yielded:
            self.yielded = True
            return "hide"
        if not is_fullscreen and self.yielded:
            self.yielded = False
            return "show"
        return None


@dataclass(frozen=True)
class Window:
    rect: tuple[int, int, int, int]
    owner_pid: int
    class_name: str
    visible: bool = True
    iconic: bool = False
    cloaked: bool = False
    alpha: int | None = None


def should_yield_for_monitor_stack(windows, monitor_rect, *, self_pid):
    """First substantial visible window in Z order owns the decision."""
    l, t, r, b = monitor_rect
    if r <= l or b <= t:
        return False
    for window in windows:
        if (not window.visible or window.iconic or window.cloaked or window.alpha == 0
                or window.owner_pid == self_pid or window.class_name in SHELL_CLASSES):
            continue
        x, y, right, bottom = window.rect
        area = max(0, min(right, r)-max(x, l)) * max(0, min(bottom, b)-max(y, t))
        if area * 100 < 15 * (r-l) * (b-t):
            continue
        return should_yield_for_foreground(window.rect, monitor_rect, class_name=window.class_name,
                                           owner_pid=window.owner_pid, self_pid=self_pid,
                                           same_monitor=True)
    return False


def _rect(rect):
    return rect.left, rect.top, rect.right, rect.bottom


class _Desktop:
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w

        class MonitorInfo(c.Structure):
            _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT),
                        ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

        # Private function objects: changing signatures must not affect other ctypes users.
        user = c.WinDLL("user32")
        dwm = c.WinDLL("dwmapi")
        self.info = MonitorInfo
        ptr = c.POINTER

        def bind(fn, result, *args):
            fn.argtypes, fn.restype = args, result
            return fn

        self.top = bind(user.GetTopWindow, w.HWND, w.HWND)
        self.next = bind(user.GetWindow, w.HWND, w.HWND, w.UINT)
        self.visible = bind(user.IsWindowVisible, w.BOOL, w.HWND)
        self.iconic = bind(user.IsIconic, w.BOOL, w.HWND)
        self.pid = bind(user.GetWindowThreadProcessId, w.DWORD, w.HWND, ptr(w.DWORD))
        self.name = bind(user.GetClassNameW, c.c_int, w.HWND, w.LPWSTR, c.c_int)
        self.monitor = bind(user.MonitorFromWindow, w.HMONITOR, w.HWND, w.DWORD)
        self.monitor_info = bind(user.GetMonitorInfoW, w.BOOL, w.HMONITOR, ptr(MonitorInfo))
        self.bounds = bind(user.GetWindowRect, w.BOOL, w.HWND, ptr(w.RECT))
        self.style = bind(user.GetWindowLongW, w.LONG, w.HWND, c.c_int)
        self.layer = bind(user.GetLayeredWindowAttributes, w.BOOL, w.HWND,
                          ptr(w.DWORD), ptr(c.c_ubyte), ptr(w.DWORD))
        self.attr = bind(dwm.DwmGetWindowAttribute, c.c_long, w.HWND, w.DWORD, c.c_void_p, w.DWORD)
        self.context = bind(user.GetThreadDpiAwarenessContext, w.HANDLE)
        self.awareness = bind(user.GetAwarenessFromDpiAwarenessContext, c.c_int, w.HANDLE)

    def windows(self):
        import ctypes as c
        from ctypes import wintypes as w

        hwnd = self.top(None)
        seen = set()
        while hwnd and hwnd not in seen and len(seen) < 4096:
            seen.add(hwnd)
            current, hwnd = hwnd, self.next(hwnd, 2)  # GW_HWNDNEXT before inspecting a dying window
            if not self.visible(current) or self.iconic(current):
                continue
            pid = w.DWORD()
            name = c.create_unicode_buffer(256)
            if (not self.pid(current, c.byref(pid)) or pid.value == os.getpid()
                    or not self.name(current, name, len(name)) or name.value in SHELL_CLASSES):
                continue
            cloaked = w.DWORD()
            if self.attr(current, 14, c.byref(cloaked), c.sizeof(cloaked)) == 0 and cloaked.value:
                continue
            alpha = None
            if self.style(current, -20) & 0x80000:  # GWL_EXSTYLE / WS_EX_LAYERED
                opacity, flags = c.c_ubyte(), w.DWORD()
                if self.layer(current, None, c.byref(opacity), c.byref(flags)) and flags.value & 2:
                    alpha = opacity.value  # LWA_ALPHA
            rect = w.RECT()
            if self.attr(current, 9, c.byref(rect), c.sizeof(rect)) != 0:
                if not self.bounds(current, c.byref(rect)):
                    continue
            yield Window(_rect(rect), pid.value, name.value, alpha=alpha)

    def probe(self, hwnd):
        import ctypes as c
        # Both monitor info and the legacy bounds fallback must be physical pixels.
        if self.awareness(self.context()) != 2:  # DPI_AWARENESS_PER_MONITOR_AWARE
            return False
        monitor = self.monitor(hwnd, 2)
        info = self.info()
        info.cbSize = c.sizeof(info)
        if not monitor or not self.monitor_info(monitor, c.byref(info)):
            return False
        return should_yield_for_monitor_stack(self.windows(), _rect(info.rcMonitor), self_pid=os.getpid())


@lru_cache(maxsize=1)
def _desktop():
    return _Desktop()


def is_pet_monitor_fullscreen(pet_hwnd: int) -> bool:
    if sys.platform != "win32" or not pet_hwnd:
        return False
    try:
        return _desktop().probe(pet_hwnd)
    except (OSError, AttributeError, TypeError, ValueError):
        return False

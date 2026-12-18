"""Detect fullscreen foreground applications on the pet's monitor and coordinate yield/restore."""
from dataclasses import dataclass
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


def is_pet_monitor_fullscreen(pet_hwnd: int) -> bool:
    """Probe Windows foreground window bounds against the monitor hosting pet_hwnd."""
    if sys.platform != "win32" or not pet_hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        fg = user32.GetForegroundWindow()
        if not fg or fg == pet_hwnd:
            return False
        if not user32.IsWindowVisible(fg) or user32.IsIconic(fg):
            return False

        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(fg, ctypes.byref(owner_pid))

        class_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(fg, class_buf, 256)

        win_rect = wintypes.RECT()
        if not user32.GetWindowRect(fg, ctypes.byref(win_rect)):
            return False

        monitor_nearest = 2
        fg_mon = user32.MonitorFromWindow(fg, monitor_nearest)
        pet_mon = user32.MonitorFromWindow(wintypes.HWND(pet_hwnd), monitor_nearest)
        if not fg_mon or not pet_mon or fg_mon != pet_mon:
            return False

        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(fg_mon, ctypes.byref(info)):
            return False

        mon = info.rcMonitor
        return should_yield_for_foreground(
            (win_rect.left, win_rect.top, win_rect.right, win_rect.bottom),
            (mon.left, mon.top, mon.right, mon.bottom),
            class_name=class_buf.value,
            owner_pid=owner_pid.value,
            self_pid=os.getpid(),
            same_monitor=True,
        )
    except (OSError, AttributeError, TypeError, ValueError):
        return False

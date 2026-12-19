"""Live V1.0.2 daily-use baseline check and Windows memory sampling.

Uses an isolated temp settings file and demo quota; never touches user profiles.
"""
import ctypes
from ctypes import wintypes
from dataclasses import replace
import json
from pathlib import Path
import sys

from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from idle_policy import ACTIVITY_RANGES
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from transitions import PoseEntries


class _ProcessMemoryCountersEx(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def sample_memory_mib() -> dict[str, float]:
    counters = _ProcessMemoryCountersEx()
    counters.cb = ctypes.sizeof(counters)
    k32 = ctypes.windll.kernel32
    k32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCountersEx),
        wintypes.DWORD,
    ]
    k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    ok = k32.K32GetProcessMemoryInfo(
        ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb
    )
    if not ok:
        raise ctypes.WinError()
    mib = 1024 * 1024
    return {
        "working_set_mib": round(counters.WorkingSetSize / mib, 2),
        "private_mib": round(counters.PrivateUsage / mib, 2),
        "peak_working_set_mib": round(counters.PeakWorkingSetSize / mib, 2),
    }


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _in_work_area(pet: Pet, area) -> bool:
    return (
        pet.x() >= area.left()
        and pet.y() >= area.top()
        and pet.x() + pet.width() - 1 <= area.right()
        and pet.y() + pet.height() - 1 <= area.bottom()
    )


def run_check(pack_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=False)
    screen = QApplication.primaryScreen()
    area = screen.availableGeometry()
    screens_info = [
        {
            "name": s.name(),
            "geometry": list(s.geometry().getRect()),
            "available_geometry": list(s.availableGeometry().getRect()),
            "device_pixel_ratio": round(s.devicePixelRatio(), 3),
        }
        for s in QApplication.screens()
    ]
    memory = {}
    checks = {}

    sidecar = pack_dir / "pose-transitions.json"
    entries = PoseEntries(pack_dir / "index.json", sidecar if sidecar.is_file() else None)
    prefs = Preferences(output_dir / "settings.ini")
    pet = Pet(MotionPack(pack_dir), entries=entries, live_quota=False, preferences=prefs)
    # Stub fullscreen probe so unrelated desktop windows cannot flake this baseline.
    fullscreen_active = False
    pet.controls._fullscreen_probe = lambda hwnd: fullscreen_active
    pet.controls.fullscreen_timer.stop()
    try:
        # 1. Startup idle at 256px
        pet.move(area.left() + 120, area.top() + 140)
        pet.show()
        wait(450)
        assert (pet.width(), pet.height()) == (256, 256)
        assert pet.presented and pet.presented[0] == "idle"
        assert _in_work_area(pet, area)
        memory["startup_idle_256"] = sample_memory_mib()
        checks["startup_idle_256"] = "passed"

        # 2. Switch 256 -> 320 floating
        assert prefs.save(replace(prefs.options, pet_size=320))
        pet.controls.apply_options()
        wait(300)
        assert (pet.width(), pet.height()) == (320, 320)
        assert _in_work_area(pet, area)
        memory["idle_320"] = sample_memory_mib()
        checks["size_switch_floating_320"] = "passed"

        # 3. Dock right at 320px and verify badge offset
        pet.start_dock("right", screen)
        wait(1800)
        assert pet.dock_phase == "rest"
        assert pet.x() == area.right() - 320 + 1
        assert pet.quota_ui.badge.isVisible()
        badge_offset_320 = pet.quota_ui.badge.y() - pet.y()
        assert badge_offset_320 == round(320 * 26 / 256)
        memory["dock_rest_320"] = sample_memory_mib()
        checks["dock_right_320_badge_offset"] = badge_offset_320

        # 4. Resize 320 -> 256 while docked right
        assert prefs.save(replace(prefs.options, pet_size=256))
        pet.controls.apply_options()
        wait(200)
        assert pet.dock_phase == "rest"
        assert (pet.width(), pet.height()) == (256, 256)
        assert pet.x() == area.right() - 256 + 1
        badge_offset_256 = pet.quota_ui.badge.y() - pet.y()
        assert badge_offset_256 == 26
        checks["dock_right_resize_256_badge_offset"] = badge_offset_256

        # 5. Quota detail card open/close while docked
        pet.quota_ui.open()
        wait(200)
        assert pet.quota_ui.detail.isVisible() and not pet.timer.isActive()
        memory["quota_card"] = sample_memory_mib()
        pet.quota_ui.detail.hide()
        wait(200)
        assert pet.timer.remainingTime() > 5000
        checks["quota_card_pause_resume"] = "passed"

        # 6. Manual peek and long-press lift/release landing
        pet.request_peek()
        wait(220)
        assert pet.dock_phase == "extend"
        wait(2700)
        assert pet.dock_phase == "rest"
        center = QPoint(pet.width() // 2, pet.height() // 2)
        QTest.mousePress(pet, Qt.LeftButton, pos=center)
        wait(280)
        assert pet.dock is None and pet.action == "lift"
        QTest.mouseRelease(pet, Qt.LeftButton, pos=center)
        wait(140)
        assert pet.action == "land"
        for _ in range(35):
            if pet.action == "idle":
                break
            wait(100)
        assert pet.action == "idle", f"expected idle after land, got {pet.action}"
        checks["peek_lift_land_idle"] = "passed"

        # 7. Dock left at 256px and verify badge offset
        pet.start_dock("left", screen)
        wait(1800)
        assert pet.dock_phase == "rest"
        assert pet.x() == area.left()
        assert pet.quota_ui.badge.isVisible()
        assert pet.quota_ui.badge.y() - pet.y() == 26
        pet.clear_dock()
        pet.sync_action()
        checks["dock_left_256_badge_offset"] = 26

        # 8. Activity level switching
        for level in ("quiet", "lively", "standard"):
            assert prefs.save(replace(prefs.options, activity=level))
            pet.controls.apply_options()
            lo, hi = ACTIVITY_RANGES[level]
            assert pet.idle_policy.activity == level
            assert lo <= pet.idle_policy.due <= hi
        checks["activity_levels"] = "passed"

        # 9. Fullscreen yield + manual hide precedence + reveal
        fullscreen_active = True
        pet.controls.poll_fullscreen()
        assert not pet.isVisible() and pet.controls.fullscreen_controller.yielded
        fullscreen_active = False
        pet.controls.poll_fullscreen()
        assert pet.isVisible() and not pet.controls.fullscreen_controller.yielded

        pet.controls.toggle_visibility()
        wait(250)
        assert not pet.isVisible() and pet.controls.fullscreen_controller.user_hidden
        memory["hidden"] = sample_memory_mib()

        fullscreen_active = True
        pet.controls.poll_fullscreen()
        assert not pet.isVisible()
        fullscreen_active = False
        pet.controls.poll_fullscreen()
        assert not pet.isVisible()

        pet.controls.reveal()
        wait(350)
        assert pet.isVisible() and pet.presented and pet.presented[0] == "idle"
        assert pet.timer.isActive()
        checks["fullscreen_yield_and_manual_hide"] = "passed"

        result = {
            "status": "passed",
            "screens": screens_info,
            "checks": checks,
            "memory_mib": memory,
        }
        (output_dir / "daily-baseline.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
        return result
    finally:
        pet.close()


if __name__ == "__main__":
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == "windows", f"expected windows platform, got {app.platformName()}"
    pack_arg, out_arg = map(Path, sys.argv[1:3])
    summary = run_check(pack_arg, out_arg)
    print(f"PASS: V1.0.2 daily baseline ({len(summary['checks'])} checks, {len(summary['memory_mib'])} memory samples)")

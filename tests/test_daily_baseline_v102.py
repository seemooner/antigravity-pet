"""V1.0.2 daily-use baseline tests: mixed-DPI drag/dock, sizing, activity, and fullscreen yield."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lz4 import block
from PySide6.QtWidgets import QApplication

from drag_position import clamp_origin, physical_point, shared_sides
from fullscreen_yield import FullscreenYieldController
from idle_policy import ACTIVITY_RANGES
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import DOCK_TRIGGER_PX, Pet


def _make_full_dock_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((120, 80, 220, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    frame = [[0, len(chunk), 0, 0, 1, 1, 33]]
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": list(frame)}
        for name in ("idle", "lift", "hold", "land", "quota")
    }
    for side in ("left", "right"):
        tracks[f"edge_enter_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 21}
        tracks[f"edge_peek_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 78}
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


def _dock_side_for_drop(cursor_x: int, work: tuple[int, int, int, int],
                        shared: set[str], dock_sides=("left", "right")) -> str | None:
    left, _, right_excl, _ = work
    for side, edge in (("left", left), ("right", right_excl - 1)):
        if side in dock_sides and abs(cursor_x - edge) <= DOCK_TRIGGER_PX and side not in shared:
            return side
    return None


class MixedDpiBidirectionalTests(unittest.TestCase):
    primary_125 = (0, 0, 2048, 1152, 1.25)       # physical 2560x1440 at (0, 0)
    right_150 = (2560, 0, 1707, 960, 1.5)        # physical ~2560x1440 at (2560, 0)
    left_150 = (-2560, 0, 1707, 960, 1.5)        # physical ~2560x1440 at (-2560, 0)
    short_right_150 = (2560, 0, 1280, 720, 1.5)  # physical 1920x1080 at (2560, 0)

    def test_bidirectional_drag_clamping_and_snap_primary_to_right_150(self):
        screens = [self.primary_125, self.right_150]
        p_work = (0, 0, 2048, 1152)
        s_work = (2560, 0, 2560 + 1707, 960)

        # Primary -> secondary across shared right seam.
        p_shared = shared_sides(self.primary_125, screens, (2045, 400))
        self.assertEqual(p_shared, {"right"})
        self.assertEqual(clamp_origin(1980, 300, 256, 256, p_work, p_shared), (1980, 300))
        self.assertEqual(clamp_origin(1980, -40, 256, 256, p_work, p_shared), (1980, 0))
        self.assertIsNone(_dock_side_for_drop(2045, p_work, p_shared))
        # Outer left edge on primary still clamps and allows left dock.
        p_left_shared = shared_sides(self.primary_125, screens, (4, 400))
        self.assertNotIn("left", p_left_shared)
        self.assertEqual(clamp_origin(-50, 300, 256, 256, p_work, p_left_shared), (0, 300))
        self.assertEqual(_dock_side_for_drop(4, p_work, p_left_shared), "left")

        # Secondary -> primary across shared left seam.
        s_shared = shared_sides(self.right_150, screens, (2562, 400))
        self.assertEqual(s_shared, {"left"})
        self.assertEqual(clamp_origin(2500, 300, 320, 320, s_work, s_shared), (2500, 300))
        self.assertIsNone(_dock_side_for_drop(2562, s_work, s_shared))
        # Outer right edge on secondary still clamps and allows right dock.
        s_right_shared = shared_sides(self.right_150, screens, (2560 + 1706, 400))
        self.assertNotIn("right", s_right_shared)
        self.assertEqual(
            clamp_origin(2560 + 1600, 300, 320, 320, s_work, s_right_shared),
            (2560 + 1707 - 320, 300),
        )
        self.assertEqual(_dock_side_for_drop(2560 + 1706, s_work, s_right_shared), "right")

    def test_bidirectional_negative_left_150_and_shorter_right_exposure(self):
        neg_screens = [self.left_150, self.primary_125]
        self.assertEqual(shared_sides(self.primary_125, neg_screens, (2, 300)), {"left"})
        self.assertEqual(shared_sides(self.left_150, neg_screens, (-2560 + 1705, 300)), {"right"})
        self.assertEqual(physical_point(self.primary_125, (-50, 100)), (-62, 125))
        self.assertEqual(physical_point(self.left_150, (-2560 + 100, 100)), (-2410, 150))

        # Below the shorter secondary monitor (physical y = 1250 >= 1080), edge is exterior.
        short_screens = [self.primary_125, self.short_right_150]
        self.assertEqual(shared_sides(self.primary_125, short_screens, (2047, 1000)), set())
        self.assertEqual(shared_sides(self.primary_125, short_screens, (2047, 500)), {"right"})


class DailyBaselinePetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_size_switch_preserves_bounds_dock_alignment_and_badge_offset(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_full_dock_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            try:
                screen = QApplication.primaryScreen()
                area = screen.availableGeometry()
                # Floating near bottom-right corner stays contained when enlarged.
                pet.move(area.right() - 256 + 1, area.bottom() - 256 + 1)
                pet.set_pet_size(320)
                self.assertEqual((pet.width(), pet.height()), (320, 320))
                self.assertLessEqual(pet.x() + pet.width() - 1, area.right())
                self.assertLessEqual(pet.y() + pet.height() - 1, area.bottom())
                self.assertGreaterEqual(pet.x(), area.left())
                self.assertGreaterEqual(pet.y(), area.top())

                # Docked left: x stays pinned to area.left() and badge offset scales.
                pet.set_pet_size(256)
                # Size assertions use a single monitor regardless of the host.
                from unittest.mock import patch
                topology = patch.object(QApplication, "screens", return_value=[screen])
                topology.start()
                self.addCleanup(topology.stop)
                pet.start_dock("left", screen)
                pet.quota_ui.anchor()
                self.assertEqual(pet.x(), area.left())
                self.assertEqual(pet.quota_ui.badge.y() - pet.y(), round(256 * 26 / 256))
                pet.set_pet_size(320)
                self.assertEqual(pet.x(), area.left())
                self.assertEqual(pet.quota_ui.badge.y() - pet.y(), round(320 * 26 / 256))
                pet.clear_dock()

                # Docked right: right edge stays pinned and badge offset scales back cleanly.
                pet.start_dock("right", screen)
                pet.quota_ui.anchor()
                self.assertEqual(pet.x(), area.right() - 320 + 1)
                self.assertEqual(pet.quota_ui.badge.y() - pet.y(), round(320 * 26 / 256))
                pet.set_pet_size(256)
                self.assertEqual(pet.x(), area.right() - 256 + 1)
                self.assertEqual(pet.quota_ui.badge.y() - pet.y(), round(256 * 26 / 256))
                pet.clear_dock()
            finally:
                pet.close()

    def test_activity_switching_and_fullscreen_yield_with_manual_hide_and_drag(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_full_dock_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            try:
                # Activity level updates IdlePolicy bounds immediately.
                for level in ("quiet", "lively", "standard"):
                    self.assertTrue(prefs.save(replace(prefs.options, activity=level)))
                    pet.controls.apply_options()
                    lo, hi = ACTIVITY_RANGES[level]
                    self.assertEqual(pet.idle_policy.activity, level)
                    self.assertGreaterEqual(pet.idle_policy.due, lo)
                    self.assertLessEqual(pet.idle_policy.due, hi)

                # Pure controller guard: dragging suppresses yield transition.
                ctrl = FullscreenYieldController(enabled=True, user_hidden=False)
                self.assertIsNone(ctrl.update(True, busy_dragging=True))
                self.assertFalse(ctrl.yielded)
                self.assertEqual(ctrl.update(True, busy_dragging=False), "hide")

                # Live DesktopControls polling respects drag, fullscreen exit, and manual hide.
                pet.show()
                pet.controls._fullscreen_probe = lambda hwnd: True
                pet.gesture = 1
                pet.controls.poll_fullscreen()
                self.assertTrue(pet.isVisible())
                self.assertFalse(pet.controls.fullscreen_controller.yielded)

                pet.gesture = None
                pet.controls.poll_fullscreen()
                self.assertFalse(pet.isVisible())
                self.assertTrue(pet.controls.fullscreen_controller.yielded)

                pet.controls._fullscreen_probe = lambda hwnd: False
                pet.controls.poll_fullscreen()
                self.assertTrue(pet.isVisible())
                self.assertFalse(pet.controls.fullscreen_controller.yielded)

                # Manual hide stays hidden across fullscreen enter and exit.
                pet.controls.toggle_visibility()
                self.assertFalse(pet.isVisible())
                self.assertTrue(pet.controls.fullscreen_controller.user_hidden)
                pet.controls._fullscreen_probe = lambda hwnd: True
                pet.controls.poll_fullscreen()
                pet.controls._fullscreen_probe = lambda hwnd: False
                pet.controls.poll_fullscreen()
                self.assertFalse(pet.isVisible())

                # Explicit reveal restores visibility.
                pet.controls.reveal()
                self.assertTrue(pet.isVisible())
                self.assertFalse(pet.controls.fullscreen_controller.user_hidden)
            finally:
                pet.close()


if __name__ == "__main__":
    unittest.main()

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lz4 import block
from PySide6.QtWidgets import QApplication

from fullscreen_yield import FullscreenYieldController, should_yield_for_foreground
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet


def _make_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((100, 50, 200, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": [[0, len(chunk), 0, 0, 1, 1, 33]]}
        for name in ("idle", "lift", "hold", "land", "quota")
    }
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


class FullscreenGeometryTests(unittest.TestCase):
    monitor = (0, 0, 1920, 1080)

    def test_fullscreen_and_non_fullscreen_bounds(self):
        self.assertTrue(should_yield_for_foreground(
            (0, 0, 1920, 1080), self.monitor,
            class_name="SDL_app", owner_pid=200, self_pid=100, same_monitor=True,
        ))
        self.assertTrue(should_yield_for_foreground(
            (1, 1, 1919, 1079), self.monitor,
            class_name="Chrome_WidgetWin_1", owner_pid=200, self_pid=100, same_monitor=True,
        ))
        # Maximized window leaves taskbar uncovered (bottom 1040 < 1078).
        self.assertFalse(should_yield_for_foreground(
            (-8, -8, 1928, 1040), self.monitor,
            class_name="Chrome_WidgetWin_1", owner_pid=200, self_pid=100, same_monitor=True,
        ))

    def test_shell_own_pid_and_other_monitor_are_ignored(self):
        for cls in ("Progman", "WorkerW", "Shell_TrayWnd"):
            self.assertFalse(should_yield_for_foreground(
                self.monitor, self.monitor,
                class_name=cls, owner_pid=200, self_pid=100, same_monitor=True,
            ))
        self.assertFalse(should_yield_for_foreground(
            self.monitor, self.monitor,
            class_name="Qt6Window", owner_pid=100, self_pid=100, same_monitor=True,
        ))
        self.assertFalse(should_yield_for_foreground(
            self.monitor, self.monitor,
            class_name="SDL_app", owner_pid=200, self_pid=100, same_monitor=False,
        ))


class FullscreenControllerTests(unittest.TestCase):
    def test_hide_restore_and_precedence(self):
        ctrl = FullscreenYieldController(enabled=True, user_hidden=False)
        self.assertIsNone(ctrl.update(False))
        self.assertEqual(ctrl.update(True), "hide")
        self.assertIsNone(ctrl.update(True))
        # Dragging suppresses restore/hide transition until released.
        self.assertIsNone(ctrl.update(False, busy_dragging=True))
        self.assertTrue(ctrl.yielded)
        self.assertEqual(ctrl.update(False, busy_dragging=False), "show")
        self.assertFalse(ctrl.yielded)

        # User-initiated hide is never undone by fullscreen exit.
        ctrl.set_user_hidden(True)
        self.assertIsNone(ctrl.update(True))
        self.assertIsNone(ctrl.update(False))
        self.assertIsNone(ctrl.set_enabled(False))

        # Disabling while yielded restores visibility.
        ctrl.set_user_hidden(False)
        ctrl.set_enabled(True)
        self.assertEqual(ctrl.update(True), "hide")
        self.assertEqual(ctrl.set_enabled(False), "show")
        self.assertFalse(ctrl.yielded)


class DesktopOptionsIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_pet_size_activity_fullscreen_settings_and_yield_cycle(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            ini_path = root / "settings.ini"
            prefs = Preferences(ini_path)
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            try:
                self.assertEqual((pet.width(), pet.height()), (256, 256))
                self.assertEqual(pet.idle_policy.activity, "standard")
                self.assertTrue(prefs.options.fullscreen_yield)

                dialog = pet.controls.settings
                dialog.open_current()
                dialog.pet_size.setCurrentIndex(dialog.pet_size.findData(320))
                dialog.activity.setCurrentIndex(dialog.activity.findData("lively"))
                dialog.fullscreen_yield.setChecked(False)
                dialog.commit()

                self.assertEqual((pet.width(), pet.height()), (320, 320))
                self.assertEqual(pet.idle_policy.activity, "lively")
                self.assertFalse(pet.controls.fullscreen_timer.isActive())

                reloaded = Preferences(ini_path)
                self.assertEqual(reloaded.options.pet_size, 320)
                self.assertEqual(reloaded.options.activity, "lively")
                self.assertFalse(reloaded.options.fullscreen_yield)

                # Re-enable fullscreen yield and verify hide/restore polling.
                dialog.open_current()
                dialog.fullscreen_yield.setChecked(True)
                dialog.commit()
                self.assertTrue(pet.controls.fullscreen_timer.isActive())
                pet.show()
                self.assertTrue(pet.isVisible())
                pet.controls._fullscreen_probe = lambda hwnd: True
                pet.controls.poll_fullscreen()
                self.assertFalse(pet.isVisible())
                self.assertTrue(pet.controls.fullscreen_controller.yielded)
                pet.controls._fullscreen_probe = lambda hwnd: False
                pet.controls.poll_fullscreen()
                self.assertTrue(pet.isVisible())
                self.assertFalse(pet.controls.fullscreen_controller.yielded)
            finally:
                pet.close()

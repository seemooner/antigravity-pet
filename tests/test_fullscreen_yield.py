import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lz4 import block
from PySide6.QtWidgets import QApplication

from fullscreen_yield import (FullscreenYieldController, Window, should_yield_for_foreground,
                              should_yield_for_monitor_stack)
from test_placement import PetFixture, Screen
from unittest.mock import patch
from PySide6.QtCore import QRect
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


class StackTests(unittest.TestCase):
    def test_coverage_and_occlusion(self):
        monitor = (0, 0, 1000, 1000)
        full = Window((-1000, 0, 1000, 1000), 2, "ToolPlayer")

        def probe(*windows):
            return should_yield_for_monitor_stack(windows, monitor, self_pid=1)

        self.assertTrue(probe(Window((-900, 0, 10, 1000), 3, "Other"),
                              Window((0, 0, 149, 1000), 3, "Float"), full))
        self.assertFalse(probe(Window((0, 0, 150, 1000), 3, "Editor"), full))
        for inset in (0, 2, 3, 40):
            self.assertEqual(probe(Window((0, 0, 1000, 1000-inset), 2, "App"), full), inset <= 2)
        for props in (dict(visible=False), dict(iconic=True), dict(cloaked=True), dict(alpha=0)):
            self.assertTrue(probe(Window((0, 0, 800, 800), 3, "Overlay", **props), full))
        self.assertFalse(probe(Window(monitor, 1, "Pet"), Window(monitor, 3, "Progman")))


class RestoreTests(PetFixture):
    def setUp(self):
        super().setUp()
        p = patch.object(QApplication, "screens", return_value=[self.screen])
        p.start()
        self.addCleanup(p.stop)

    def hide_docked(self):
        p = self.pet
        p.start_desktop()
        p.start_dock("left")
        c = p.controls
        c._fullscreen_probe = lambda hwnd: True
        c.poll_fullscreen()
        c.poll_fullscreen()
        self.assertFalse(p.isVisible())
        c._fullscreen_probe = lambda hwnd: False
        return c

    def test_exit_yielded(self):
        self.hide_docked()
        self.pet.close()
        self.assertEqual(Preferences(self.prefs.path).placement.dock_side, "left")

    def test_removal(self):
        c = self.hide_docked()
        self.pet.remove_screen(self.screen)
        self.assertIsNone(c.yield_snapshot)
        c.poll_fullscreen()
        self.assertTrue(self.pet.isVisible())
        self.assertIsNone(self.pet.dock)

    def test_defer_then_restore(self):
        c = self.hide_docked()
        animation = self.pet.machine.play_interaction(10000)
        c.poll_fullscreen()
        self.assertIsNotNone(c.pending_restore)
        self.pet.machine.finish_playback(animation)
        c._resume_dock(c.restore_generation)
        self.assertEqual(self.pet.dock.side, "left")

    def test_new_move_cancels(self):
        c = self.hide_docked()
        animation = self.pet.machine.play_interaction(10000)
        c.poll_fullscreen()
        generation = c.restore_generation
        c.move_to_screen(self.screen)
        self.pet.machine.finish_playback(animation)
        c._resume_dock(generation)
        self.assertIsNone(self.pet.dock)
        self.assertIsNone(c.pending_restore)

    def test_mixed_dpi_move_and_removal(self):
        left = Screen("A", QRect(-1920, 0, 1280, 720))
        right = Screen("B", QRect(0, 0, 2048, 1152))
        left.devicePixelRatio = lambda: 1.5
        right.devicePixelRatio = lambda: 1.25
        screens = [left, right]
        p, c = self.pet, self.pet.controls
        with patch.object(QApplication, "screens", return_value=screens), \
                patch.object(QApplication, "primaryScreen", return_value=right):
            c.move_to_screen(left)
            self.assertIn("right", p.dock_edges(left))
            p.start_dock("left", left)
            c._fullscreen_probe = lambda hwnd: True
            c.poll_fullscreen()
            self.assertEqual(c.yield_snapshot[1:], (left, "left"))
            c.move_to_screen(right)
            c._fullscreen_probe = lambda hwnd: False
            c.poll_fullscreen()
            self.assertTrue(right.geometry().contains(p.geometry()))
            self.assertIsNone(p.dock)
            c.move_to_screen(left)
            p.start_dock("left", left)
            c._fullscreen_probe = lambda hwnd: True
            c.poll_fullscreen()
            screens.remove(left)
            p.remove_screen(left)
            c._fullscreen_probe = lambda hwnd: False
            c.poll_fullscreen()
            self.assertTrue(right.geometry().contains(p.geometry()))
            self.assertEqual(self.prefs.placement.screen, "B")
            self.assertIsNone(p.dock)

    def test_free_position_before_hide(self):
        p = self.pet
        p.start_desktop()
        p.move(200, 125)
        p.controls._fullscreen_probe = lambda hwnd: True
        p.controls.poll_fullscreen()
        p.move(10, 30)
        p.close()
        self.assertEqual(Preferences(self.prefs.path).placement.rx,
                         200/(self.screen.availableGeometry().width()-p.width()))

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, QSize, QSettings
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from preferences_import import preview_preferences
from placement import Placement, best_screen, capture, origin
from test_daily_baseline_v102 import _make_full_dock_pack


class Screen:
    def __init__(self, name, rect, serial=""):
        self.name = lambda: name
        self.geometry = self.availableGeometry = lambda: rect
        self.serialNumber = lambda: serial
        self.devicePixelRatio = lambda: 1.0


class PlacementTests(unittest.TestCase):
    def test_identity_and_geometry(self):
        left = Screen("X", QRect(-900, -20, 900, 600), "1")
        right = Screen("X", QRect(0, 0, 900, 600), "2")
        rect = QRect(-50, 5, 256, 256)
        self.assertIs(best_screen(rect, [left, right]), right)
        self.assertIsNone(best_screen(rect, []))
        saved = capture(left, QPoint(-256, 324), QSize(256, 256), "right")
        self.assertIs(saved.resolve([right, left]), left)
        self.assertIs(saved.resolve([right]), right)
        self.assertIsNone(replace(saved, serial="").resolve([left, right]))
        self.assertIsNone(replace(saved, screen="").resolve([Screen("", rect)]))
        self.assertIsNone(replace(saved, screen="missing").resolve([left]))
        self.assertEqual(origin(left.geometry(), QSize(320, 320), saved.rx, saved.ry), QPoint(-320, 260))

    def test_invalid_and_rollback(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"settings.ini"
            prefs = Preferences(path)
            for v in (True, float("nan"), -1, 1.01, "0"):
                with self.assertRaises(ValueError):
                    Placement("test", v, 0)
            prefs.store.setValue("placement/state", "{")
            self.assertIsNone(Preferences(path).placement)
            saved = Placement("test", .1, .2)
            with patch.object(QSettings, "status", return_value=QSettings.AccessError):
                self.assertFalse(prefs.save_placement(saved))
                self.assertEqual(prefs.store.value("placement/state"), "{")
                self.assertIsNone(prefs.placement)
            self.assertTrue(prefs.save_placement(saved))
            with patch.object(QSettings, "sync", side_effect=AssertionError):
                self.assertTrue(prefs.save_placement(saved))
            preview = preview_preferences({"theme": "light", "placement": {}}, vars(prefs.options), [])
            self.assertIn("placement", preview.unknown_keys)
            self.assertEqual(Preferences(path).placement, saved)  # Cancel preview.
            prefs.save(replace(prefs.options, theme=preview.fields["theme"].suggested_value,
                               pet_size=320))
            self.assertEqual(Preferences(path).placement, saved)


class PetFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    persist_position = True

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        _make_full_dock_pack(root/"pack")
        self.prefs = Preferences(root/"settings.ini")
        self.screen = self.app.primaryScreen()
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
            self.pet = Pet(MotionPack(root/"pack"), preferences=self.prefs,
                           persist_position=self.persist_position)
        self.addCleanup(self.pet.close)
        self.pet.controls.fullscreen_timer.stop()
        self.pet.ambient_enabled = False


class ReportTests(PetFixture):
    persist_position = False

    def test_report(self):
        with patch.object(QApplication, "screens", return_value=[self.screen]), \
                patch.object(self.prefs, "save_placement", side_effect=AssertionError):
            self.pet.start_desktop()
            self.pet.start_dock("left")
            self.doCleanups()


class LifecycleTests(PetFixture):

    def test_restore_shared_hidden_without_tray(self):
        self.prefs.options = replace(self.prefs.options, start_hidden=True)
        self.prefs.placement = Placement("X", 1, 1, "right")
        with patch.object(Placement, "resolve", return_value=self.screen), \
                patch.object(self.pet, "shared_edges", return_value={"right"}):
            self.pet.start_desktop()
        self.assertTrue(self.pet.isVisible())
        self.assertFalse(self.pet.controls.fullscreen_controller.user_hidden)
        self.assertIsNone(self.pet.dock)
        self.assertEqual(self.prefs.placement.dock_side, "")

    def test_stable_and_removal(self):
        p = self.pet
        with patch.object(QApplication, "screens", return_value=[self.screen]):
            p.start_desktop()
            p.start_dock("left")
            p.move(-8000, 10)
            p.reconcile_screens()
            self.assertIs(p.dock_screen, self.screen)
            saved = self.prefs.placement
            p.drag_screen = self.screen
            p.drop_target = "right", self.screen
            p.remember_position()
            self.assertEqual(self.prefs.placement, saved)
            p.remove_screen(self.screen)
            self.assertIsNone(p.drag_screen)
            self.assertIsNone(p.dock_screen)
            self.assertIsNone(p.drop_target)
        with patch.object(QApplication, "screens", return_value=[]):
            p.reconcile_screens()

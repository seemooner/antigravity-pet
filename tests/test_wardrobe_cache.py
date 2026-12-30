import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from pet_preferences import Preferences
from test_phase2_rendering import make_pack
from tools import rig_v19_r5 as rig
import wardrobe as w


class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        self.pet = QWidget()
        self.addCleanup(self.pet.close)
        self.pet.costume = "original"
        self.pet.preferences = Preferences(root / "prefs.ini")
        self.pet.base_pack = make_pack(root / "base", classic=True)
        folder = root / "v19-polish/rainbow"
        folder.parent.mkdir()
        make_pack(folder, classic=True)
        self.atlas = root / "v19-poses/0.png"
        self.atlas.parent.mkdir()
        self.paint("red")
        self.files = (self.atlas, folder / "index.json", folder / "frames.bin")
        self.enterContext(patch.object(w, "ROOT", root))
        self.enterContext(patch.object(rig, "root", self.atlas.parent))
        self.enterContext(patch.object(w, "MANIFEST", root / "manifest.json"))
        self.enterContext(patch.object(w, "FROZEN", True))
        self.record()
        self.addCleanup(rig.layers.cache_clear)

    def paint(self, color):
        image = QImage(626, 313, QImage.Format_RGBA8888)
        image.fill(color)
        self.assertTrue(image.save(str(self.atlas)))

    def record(self):
        hashes = {p.relative_to(self.root).as_posix(): w.digest(p) for p in self.files}
        w.MANIFEST.write_text(json.dumps(dict(asset_layout="wardrobe-v1", assets=hashes)))

    def available(self):
        dialog = w.Wardrobe(self.pet)
        self.addCleanup(dialog.hide)
        return dialog.group.button(w.COSTUMES.index("rainbow")).isEnabled()

    def test_manifest_damage_repair_and_failed_wear(self):
        self.assertTrue(self.available())
        w.MANIFEST.write_text('{"asset_layout":"wardrobe-v1","assets":{}}')
        self.assertFalse(self.available())
        self.record()
        self.assertTrue(self.available())
        for path in self.files:
            saved = path.read_bytes()
            for damage in (None, b"bad"):
                with self.subTest(path=path.name, damage=damage):
                    if damage is None:
                        path.unlink()
                    else:
                        path.write_bytes(damage)
                    self.assertFalse(self.available())
                    self.assertFalse(w.wear(self.pet, "rainbow", False))
                    self.assertEqual(self.pet.costume, "original")
                    self.assertTrue(w.visible_image(rig.rig(0, "idle", .2)))
                    path.write_bytes(saved)
                    self.assertTrue(self.available())

    def test_pixels_refresh_and_cache_isolation(self):
        with patch.object(w, "costume_pack", wraps=w.costume_pack) as load:
            before = w.card_image(self.pet, "rainbow")
            self.assertEqual(before, w.card_image(self.pet, "rainbow"))
            self.assertEqual(load.call_count, 1)
            other = QWidget()
            other.base_pack = self.pet.base_pack
            w.card_image(other, "rainbow")
            self.pet.base_pack = make_pack(self.root / "other", classic=True)
            w.card_image(self.pet, "rainbow")
            self.assertEqual(load.call_count, 3)
            self.paint("blue")
            self.record()
            after = w.card_image(self.pet, "rainbow")
            self.assertNotEqual(before, after)
            self.assertEqual(rig.layers(0)[0].pixelColor(150, 150).blue(), 255)
            self.assertEqual(len(self.pet._cards), 1)

    def test_transient_thumbnail_failure_retries(self):
        with patch.object(w, "thumbnail", return_value=QImage()):
            with self.assertRaises(ValueError):
                w.card_image(self.pet, "rainbow")
        self.assertTrue(self.available())

    def test_swap_during_refresh_preserves_live_layers_and_single_atlas_read(self):
        self.assertTrue(self.available())
        self.assertEqual(rig.layers(0)[0].pixelColor(150, 150).red(), 255)
        self.paint("blue")
        self.record()
        transparent = QImage(626, 313, QImage.Format_RGBA8888)
        transparent.fill(0)
        original_pack = w.costume_pack

        def swap_mid_check(folder, base):
            self.assertTrue(transparent.save(str(self.atlas)))
            return original_pack(folder, base)

        with patch.object(w, "costume_pack", side_effect=swap_mid_check):
            with self.assertRaisesRegex(ValueError, "changed during refresh"):
                w.card_image(self.pet, "rainbow")
        # Previously valid live layers remain intact; transparent swap never published.
        self.assertEqual(rig._prepared[0][1][0].pixelColor(150, 150).red(), 255)
        self.assertTrue(w.visible_image(rig.rig(0, "idle", .2)))

        # Thumbnail failure after new atlas check also rolls back _prepared to previous valid layers.
        self.paint("green")
        self.record()
        with patch.object(w, "thumbnail", return_value=QImage()):
            with self.assertRaises(ValueError):
                w.card_image(self.pet, "rainbow")
        self.assertEqual(rig._prepared[0][1][0].pixelColor(150, 150).red(), 255)

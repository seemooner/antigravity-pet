import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import costume_paths as paths
from tools import build_manifest as build
import wardrobe


class LayoutTests(unittest.TestCase):
    def test_optional(self):
        self.assertEqual(build.profile_for("2.7.0-local")["id"], "wardrobe-v1")
        with self.assertRaises(ValueError):
            build.profile_for("2.6.0", "core-v1")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in paths.BASE | paths.FILES:
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(b"x")
            doc = build.snapshot(root, "2.7.0", "core-v1", wardrobe_root=root)
            self.assertEqual(len(paths.anchors(doc)), 12)
            for key in ("assets", "wardrobe_assets"):
                with self.assertRaises(ValueError):
                    paths.anchors(dict(doc, **{key: {}}))
            with self.assertRaises(ValueError):
                paths.anchors(dict(doc, asset_layout="wardrobe-v1"))
            (root / "v19-poses/0.png").unlink()
            with self.assertRaises(FileNotFoundError):
                build.snapshot(root, "2.7.0", "core-v1", wardrobe_root=root)

    def test_invalid_index(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rev in ("../bad", "A" * 32, 1):
                (root / "active.json").write_text(json.dumps(dict(format=1, costumes=dict(soda=rev))))
                with self.assertRaises(ValueError):
                    paths.active(root, root.parent / "unused-installed")
            with self.assertRaises(ValueError):
                paths.isolate(root, root / "nested")
        with patch.object(wardrobe, "FROZEN", False), self.assertRaises(ValueError):
            wardrobe.trusted_assets(object())

    def test_external_same_size_same_mtime_and_locked_stream_and_bound_layers(self):
        import os
        import shutil
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from diagnostics import digest
        from pet_preferences import Preferences
        from test_phase2_rendering import make_pack
        from tools import rig_v19_r5 as rig
        from types import SimpleNamespace
        from motion import FrameBuffer

        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            installed = root / "installed"
            installed.mkdir()
            user = root / "profile" / "wardrobe"
            rev = "a" * 32
            rev_dir = user / "versions" / rev
            pack_dir = rev_dir / "v19-polish" / "carbon"
            pack_dir.parent.mkdir(parents=True)
            base_pack = make_pack(root / "base", classic=True)
            shutil.copytree(root / "base", pack_dir)
            (rev_dir / "v19-poses").mkdir(parents=True)
            atlas_path = rev_dir / "v19-poses" / "1.png"
            img = QImage(626, 313, QImage.Format_RGBA8888)
            img.fill("red")
            self.assertTrue(img.save(str(atlas_path)))
            (user / "active.json").write_text(json.dumps(dict(format=1, costumes=dict(carbon=rev))), "utf8")
            prefs = Preferences(root / "profile" / "test.ini")
            pet = SimpleNamespace(
                preferences=prefs, base_pack=base_pack, pack=base_pack,
                buffer=FrameBuffer(base_pack), costume="original", costume_source=None,
                costume_layers=None, action="idle", frame=("idle", 0),
                isVisible=lambda: False, dock=None, now_ms=lambda: 0, wake=lambda: None,
                pose_key=None, pose_image=None, look=(0.0, 0.0), look_time=0,
                wardrobe_assets={n: digest(rev_dir / n) if (rev_dir / n).exists() else "b" * 64
                                 for n in paths.FILES},
            )
            self.addCleanup(lambda: pet.buffer.close())
            self.addCleanup(rig.layers.cache_clear)
            with patch.object(wardrobe, "ROOT", installed):
                self.assertTrue(wardrobe.wear(pet, "carbon", True))
                self.assertEqual(pet.costume_source[0], "external")
                self.assertIsNotNone(pet.costume_layers)
                # While worn, frames.bin holds a write/delete-denying read handle on Windows.
                frames_path = pack_dir / "frames.bin"
                if os.name == "nt":
                    with self.assertRaises(PermissionError):
                        frames_path.write_bytes(b"x" * frames_path.stat().st_size)
                # costume_status preflight against a different builtin atlas must NOT pollute worn layers.
                (installed / "v19-poses").mkdir(parents=True)
                shutil.copytree(root / "base", installed / "v19-polish" / "carbon")
                blue = QImage(626, 313, QImage.Format_RGBA8888)
                blue.fill("blue")
                self.assertTrue(blue.save(str(installed / "v19-poses" / "1.png")))
                with patch.object(wardrobe, "FROZEN", False):
                    self.assertEqual(wardrobe.costume_status(pet, "carbon"), "available")
                rendered, _ = wardrobe.pose(pet, "idle", 0, None)
                self.assertEqual(pet.costume_layers[0].pixelColor(150, 150).red(), 255)
                self.assertTrue(wardrobe.visible_image(rendered))
                # Switching to original releases the locked frames.bin handle.
                self.assertTrue(wardrobe.wear(pet, "original", True))
                self.assertIsNone(pet.costume_layers)
                # Same-size + restored-mtime modification of external frames.bin MUST fail hash verification.
                shutil.rmtree(installed / "v19-polish")
                shutil.rmtree(installed / "v19-poses")
                orig_bytes = frames_path.read_bytes()
                st_before = frames_path.stat()
                tampered = bytes([orig_bytes[0] ^ 0xFF]) + orig_bytes[1:]
                frames_path.write_bytes(tampered)
                os.utime(frames_path, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
                self.assertFalse(wardrobe.wear(pet, "carbon", True))
                self.assertEqual(pet.costume, "original")

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import build_manifest


class AssetLayoutTests(unittest.TestCase):
    def test_legacy_layouts_and_explicit_modern_layout(self):
        for release, tracks, frames in (
            ("1.5.2-local", 20, 2462), ("1.6.0-local", 24, 2930),
            ("1.8.4-local", 23, 2924), ("2.0.1", 23, 2924),
            ("3.1.0-local", 23, 2924),
        ):
            with self.subTest(release=release):
                profile = build_manifest.profile_for(release)
                self.assertEqual((profile["tracks"], profile["frames"]), (tracks, frames))
                self.assertEqual(build_manifest.profile_for(release, profile["id"]), profile)

    def test_rejects_conflicting_layout_declarations(self):
        for release, layout in (
            ("1.0.0", "wardrobe-v1"), ("2.0.1", "motion-v3"),
            ("2.0.1-local", "motion-v3"), ("3.1.0-local", "motion-v3"),
            ("3.1.0-local", "WARDROBE-V1"),
        ):
            with self.subTest(release=release, layout=layout):
                with self.assertRaisesRegex(ValueError, "Asset layout mismatch"):
                    build_manifest.profile_for(release, layout)

    def test_all_15_assets_hashed_and_required(self):
        with TemporaryDirectory() as tmp, patch.object(build_manifest, "version", return_value="fixture"):
            assets = Path(tmp)
            spec = json.loads((Path(build_manifest.__file__).parents[1] /
                               "packaging/asset-layouts.json").read_text("utf8"))
            names = spec["base_files"] + spec["wardrobe_files"]
            for name in names:
                file = assets / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(name.encode())
            for release in ("2.0.1", "3.1.0-local"):
                with self.subTest(release=release):
                    snapshot = build_manifest.snapshot(assets, release, "wardrobe-v1")
                    self.assertEqual(snapshot["asset_layout"], "wardrobe-v1")
                    self.assertEqual(set(snapshot["assets"]), set(names))
                    self.assertEqual(len(snapshot["assets"]), 15)
            for name in names:
                with self.subTest(missing=name):
                    file = assets / name
                    file.unlink()
                    with self.assertRaises(FileNotFoundError):
                        build_manifest.snapshot(assets, "3.1.0-local")
                    file.write_bytes(name.encode())

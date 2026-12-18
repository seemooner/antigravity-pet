"""Check local release packaging without using the real application or assets."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.package_zip import package


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "出包 test"
        self.archive = self.root.parent / "candidate.zip"
        for file in ("Install.ps1", "Verify.ps1", "Manage.ps1", "Menu.ps1",
                     "VERSION.txt", "SHA256.json", "AntigravityPet/AntigravityPet.exe",
                     "AntigravityPet/build.json", "AntigravityPet/素材/中文 文件.bin"):
            path = self.root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(file.encode("utf8"))

    def test_roundtrip(self):
        package(self.root, self.archive)
        with ZipFile(self.archive) as archive:
            self.assertEqual(len(archive.namelist()), 9)
            for name in archive.namelist():
                self.assertEqual(archive.read(name), name.encode("utf8"))

    def test_missing_checker_not_packaged(self):
        (self.root / "Verify.ps1").rename(self.root / "other.ps1")
        with self.assertRaises(ValueError):
            package(self.root, self.archive)
        self.assertFalse(self.archive.exists())

    def test_preserves_previous_build(self):
        self.archive.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            package(self.root, self.archive)
        self.assertEqual(self.archive.read_bytes(), b"previous")

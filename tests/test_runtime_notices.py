from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import collect_runtime_notices as notices
from tools.build_manifest import snapshot


class NoticeTests(unittest.TestCase):
    def test_notice_texts_and_credits(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            notices.main(root)
            for name, title in (("LGPL", "GNU LESSER GENERAL PUBLIC LICENSE"),
                                ("GPL", "GNU GENERAL PUBLIC LICENSE")):
                file = root / "qt-6.9.2" / f"{name}-3.0-only.txt"
                self.assertIn(title, file.read_text("utf8"))
            self.assertIn("ZipZipPipe", (root / "CHARACTER.md").read_text("utf8"))
            self.assertIn("不可商用", (root / "CHARACTER.md").read_text("utf8"))
            self.assertIn("shiboken6", (root / "qt-6.9.2/NOTICE.md").read_text("utf8"))

    def test_qt_upgrade_needs_review(self):
        with TemporaryDirectory() as directory, patch.object(notices.metadata, "version", return_value="7.0"):
            with self.assertRaisesRegex(ValueError, "Review Qt"):
                notices.main(Path(directory))

    def test_build_snapshot_tracks_notices(self):
        with TemporaryDirectory() as directory:
            assets = Path(directory)
            for name in ("frames.bin", "index.json", "pose-transitions.json"):
                (assets / name).touch()
            data = snapshot(assets, "1.0.1-local")
            for key in ("packaging/qt-6.9.2/NOTICE.md", "packaging/CHARACTER.md",
                        "tools/sign_candidate.ps1", "packaging/qt-6.9.2/LGPL-3.0-only.txt"):
                self.assertIn(key, data["sources"])

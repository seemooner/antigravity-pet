from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

from motion import MotionPack
from test_phase2_rendering import make_pack
from wardrobe import costume_pack


class WardrobeReaderTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "pack"
        self.pack = make_pack(self.folder)

    def test_single_index_and_stream(self):
        opened = []
        original = Path.open

        def counted(path, *args, **kwargs):
            if path.parent == self.folder:
                opened.append(path.name)
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", counted):
            pack = costume_pack(self.folder, self.pack)
            with pack.batch_reader():
                for name in pack.tracks:
                    self.assertTrue(pack.decode(name, 0))
        self.assertEqual(opened, ["index.json", "frames.bin"])

    def test_failure_closes_stream_and_next_read_recovers(self):
        with self.assertRaises(IndexError), self.pack.batch_reader():
            stream = self.pack._reader.stream
            self.pack.decode("idle", 999)
        self.assertTrue(stream.closed)
        self.assertTrue(self.pack.decode("idle", 0))

    def test_nested_context_and_thread_isolation(self):
        def other_thread():
            with self.pack.batch_reader():
                return self.pack._reader.stream, self.pack.decode("idle", 0)

        with self.pack.batch_reader(), ThreadPoolExecutor(1) as worker:
            stream = self.pack._reader.stream
            with self.pack.batch_reader():
                self.assertIs(stream, self.pack._reader.stream)
            other, pixels = worker.submit(other_thread).result(timeout=5)
            self.assertIsNot(other, stream)
            self.assertTrue(other.closed)
            self.assertEqual(pixels, self.pack.decode("idle", 0))

    def test_malformed_tracks_raise_resource_error(self):
        path = self.folder / "index.json"
        data = json.loads(path.read_text("utf8"))
        data["tracks"] = []
        path.write_text(json.dumps(data), encoding="utf8")
        with self.assertRaises(ValueError):
            MotionPack(self.folder)

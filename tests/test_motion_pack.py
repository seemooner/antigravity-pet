"""Exercise MotionPack and the real one-worker buffer with synthetic frames."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from lz4 import block
from PIL import Image

from motion import FrameBuffer, MotionPack
from tools.measure_media import frame_data


SIZE = 256  # Smallest supported canvas; nontransparent payload is at most 8 bytes.
TIMEOUT = 5


def sample_frame(track_id, frame_id):
    image = Image.new("RGBA", (SIZE, SIZE), (231, 17, 99, 0))
    if frame_id != 1:  # Frame 1 stays fully transparent, with nonzero hidden RGB.
        x, y = 2 + frame_id % 7, 3 + track_id
        image.putpixel((x, y), (40 + track_id, 80 + frame_id, 120, 255))
        image.putpixel((x + 1, y), (200, 100, 40, 128))
    return image


def expected_frame(track_id, frame_id):
    if frame_id == 1:
        return b""
    return bytes((40 + track_id, 80 + frame_id, 120, 255, 100, 50, 20, 128))


def write_pack(folder, specs):
    tracks = {}
    binary = bytearray()
    for track_id, (name, durations) in enumerate(specs.items()):
        rows = []
        for frame_id, duration in enumerate(durations):
            bounds, pixels = frame_data(sample_frame(track_id, frame_id), SIZE)
            chunk = block.compress(pixels, store_size=False) if pixels else b""
            rows.append([len(binary), len(chunk), *bounds, duration])
            binary.extend(chunk)
        tracks[name] = {"scale": 0.75, "offset": [4, -2], "frames": rows}
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": SIZE, "tracks": tracks}), encoding="utf8"
    )
    (folder / "frames.bin").write_bytes(binary)


class GatePack(MotionPack):
    """Only gate reads; actual decoding, submission, running, and cancellation are real."""

    def __init__(self, folder):
        super().__init__(folder)
        self.gates = {}
        self.calls = []

    def gate(self, name, index):
        started = Event()
        release = Event()
        self.gates[name, index] = (started, release)
        return started, release

    def decode(self, name, index):
        self.calls.append((name, index))
        gate = self.gates.get((name, index))
        if gate is not None:
            started, release = gate
            started.set()
            if not release.wait(TIMEOUT):
                raise TimeoutError(f"Test failed to release {name}[{index}]")
        return super().decode(name, index)


class MotionPackTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        write_pack(self.folder, {"idle": (17, 53, 9)})
        self.pack = MotionPack(self.folder)

    def test_cropped_rgba_lz4_round_trip_and_offset(self):
        track = self.pack.tracks["idle"]
        self.assertEqual(self.pack.size, 256)
        self.assertEqual(track.scale, 0.75)
        self.assertEqual(track.offset, (4, -2))
        self.assertEqual(track.frames[0][2:6], (2, 3, 2, 1))
        self.assertEqual(track.frames[2][2:6], (4, 3, 2, 1))
        self.assertEqual(self.pack.decode("idle", 0), bytes((40, 80, 120, 255, 100, 50, 20, 128)))
        self.assertEqual(self.pack.decode("idle", 2), bytes((40, 82, 120, 255, 100, 50, 20, 128)))

    def test_fully_transparent_frame_has_no_payload(self):
        row = self.pack.tracks["idle"].frames[1]
        self.assertEqual(row[1:6], (0, 0, 0, 0, 0))
        self.assertEqual(self.pack.decode("idle", 1), b"")

    def test_irregular_timing_and_exact_loop_boundaries(self):
        track = self.pack.tracks["idle"]
        self.assertEqual(track.ends, (17, 70, 79))
        ticks = (0, 16, 17, 69, 70, 78, 79, 95, 96, 158)
        self.assertEqual([track.frame_at(t, loop=True) for t in ticks],
                         [0, 0, 1, 1, 2, 2, 0, 0, 1, 0])
        self.assertEqual(track.frame_at(79), 2)

    def test_negative_and_past_end_indices_are_rejected(self):
        for index in (-1, 3):
            with self.subTest(index=index):
                with self.assertRaisesRegex(IndexError, rf"idle.*{index}"):
                    self.pack.decode("idle", index)

    def test_truncated_file_is_rejected_at_open(self):
        self.pack.path.write_bytes(self.pack.path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "Invalid index: idle"):
            MotionPack(self.folder)

    def test_short_read_after_open_has_frame_context(self):
        self.pack.path.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, r"Truncated.*idle.*0"):
            self.pack.decode("idle", 0)

    def test_decoded_size_mismatch_has_frame_context(self):
        shorter = block.compress(bytes(4), store_size=False)
        index_path = self.folder / "index.json"
        index = json.loads(index_path.read_text("utf8"))
        index["tracks"]["idle"]["frames"][0][1] = len(shorter)
        index_path.write_text(json.dumps(index), encoding="utf8")
        content = self.pack.path.read_bytes()
        self.pack.path.write_bytes(shorter + content[len(shorter):])
        pack = MotionPack(self.folder)
        with self.assertRaisesRegex(ValueError, r"Wrong frame length.*idle.*0"):
            pack.decode("idle", 0)

    def test_corrupt_lz4_block_has_frame_context(self):
        # Keep the declared length; this is a bad LZ4 block, not a short read.
        n = self.pack.tracks["idle"].frames[0][1]
        content = self.pack.path.read_bytes()
        self.pack.path.write_bytes(b"\xff" * n + content[n:])
        with self.assertRaisesRegex(ValueError, r"LZ4.*idle.*0"):
            self.pack.decode("idle", 0)


class FrameBufferTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        durations = (17, 53, 9, 22, 31, 41, 13) * 4
        write_pack(self.folder, {"idle": durations, "dial": durations, "lift": durations})
        self.pack = GatePack(self.folder)
        self.buffer = FrameBuffer(self.pack)
        self.addCleanup(self.buffer.close)

    def gate(self, track, index):
        started, release = self.pack.gate(track, index)
        self.addCleanup(release.set)  # Always unblock before shutdown, even on assertion failures.
        return started, release

    def fetch(self, buffer, index):
        # Wait for actual futures, not for arbitrary sleeps or UI timers.
        for _ in range(3):
            result = buffer.get(index)
            if result is not None:
                return result
            self.assertTrue(buffer.jobs, f"Frame {index} was not queued")
            for job in tuple(buffer.jobs.values()):
                job.result(timeout=TIMEOUT)
        self.fail(f"Frame {index} never became ready")

    def test_reader_reused_and_closed_per_buffer(self):
        self.buffer.select("idle")
        self.assertEqual(self.fetch(self.buffer, 0), self.pack.decode("idle", 0))
        first = self.buffer._stream
        self.buffer.select("lift")
        with closing(FrameBuffer(self.pack)) as second:
            second.select("dial")
            self.assertEqual(self.fetch(second, 7), self.pack.decode("dial", 7))
            self.assertEqual(self.fetch(self.buffer, 14), self.pack.decode("lift", 14))
            self.assertIs(self.buffer._stream, first)
            self.assertIsNot(first, second._stream)
        self.assertTrue(second._stream.closed)
        self.assertFalse(first.closed)
        self.buffer.close()
        self.assertTrue(first.closed)

    def test_invalid_frame_index_does_not_queue_work(self):
        self.buffer.select("idle")
        for index in (-1, 28):
            with self.subTest(index=index):
                with self.assertRaisesRegex(IndexError, rf"idle.*{index}"):
                    self.buffer.get(index)
                self.assertFalse(self.buffer.jobs)

    def test_select_cancels_queued_work_and_discards_running_old_result(self):
        old_started, old_release = self.gate("idle", 0)
        new_started, new_release = self.gate("dial", 0)
        self.buffer.select("idle")
        self.assertIsNone(self.buffer.get(0))
        self.assertTrue(old_started.wait(TIMEOUT))
        running = self.buffer.jobs[0]
        queued = tuple(job for i, job in self.buffer.jobs.items() if i != 0)
        self.assertEqual(len(queued), 5)
        self.assertTrue(running.running())

        self.buffer.select("dial")
        self.assertTrue(all(job.cancelled() for job in queued))
        self.assertFalse(running.cancelled())
        self.assertIsNone(self.buffer.get(0))
        old_release.set()
        self.assertEqual(running.result(timeout=TIMEOUT), expected_frame(0, 0))
        self.assertTrue(new_started.wait(TIMEOUT))
        self.assertIsNone(self.buffer.get(0))  # Old bytes must not masquerade as dial[0].
        self.assertNotIn(0, self.buffer.ready)

        new_release.set()
        self.assertEqual(self.fetch(self.buffer, 0), expected_frame(1, 0))
        self.assertEqual([f for f in self.pack.calls if f[0] == "idle"], [("idle", 0)])

    def test_rapid_switches_including_same_track_while_old_decode_is_running(self):
        started, release = self.gate("idle", 0)
        self.buffer.select("idle")
        self.buffer.get(0)
        self.assertTrue(started.wait(TIMEOUT))
        old_running = self.buffer.jobs[0]
        superseded = []
        for name, index in (("dial", 0), ("idle", 4), ("dial", 3), ("lift", 0)):
            self.buffer.select(name)
            self.assertFalse(self.buffer.ready)
            self.assertIsNone(self.buffer.get(index))
            if name != "lift":
                superseded.extend(self.buffer.jobs.values())
        self.assertEqual(len(superseded), 18)
        self.assertTrue(all(task.cancelled() for task in superseded))
        release.set()
        old_running.result(timeout=TIMEOUT)
        self.assertEqual(self.fetch(self.buffer, 0), expected_frame(2, 0))
        self.assertEqual([call for call in self.pack.calls if call[0] != "lift"], [("idle", 0)])

    def test_continuous_frames_respect_16_frame_cap_including_loop(self):
        for limit in (16, 64):
            with self.subTest(limit=limit), closing(FrameBuffer(self.pack, limit=limit)) as buffer:
                buffer.select("idle")
                track = self.pack.tracks["idle"]
                for index, time in enumerate((0, *track.ends)):
                    frame = track.frame_at(time, loop=True)
                    self.assertEqual(frame, index % 28)
                    self.assertEqual(self.fetch(buffer, frame), expected_frame(0, frame))
                    self.assertLessEqual(len(buffer.ready), 16)
                    if index == 27:
                        self.assertNotIn(0, buffer.ready)  # The wrapped frame is genuinely reloaded.
                self.assertIn(0, buffer.ready)

    def test_failed_decode_is_not_replayed_on_every_frame(self):
        original = self.pack.path.read_bytes()
        count = self.pack.tracks["idle"].frames[0][1]
        started, release = self.gate("idle", 0)
        self.buffer.select("idle")
        self.buffer.get(0)
        self.assertTrue(started.wait(TIMEOUT))
        self.pack.path.write_bytes(b"\xff" * count + original[count:])
        failed = self.buffer.jobs[0]
        release.set()
        error = failed.exception(timeout=TIMEOUT)
        self.assertIsNotNone(error)
        with self.assertRaises(type(error)):
            self.buffer.get(1)
        self.assertNotIn(0, self.buffer.jobs)
        self.assertEqual(self.fetch(self.buffer, 1), b"")

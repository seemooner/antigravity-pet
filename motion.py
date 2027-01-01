"""Monotonic frame selection and bounded, asynchronous frame decoding."""
from bisect import bisect_right
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import accumulate
import json
import os
from pathlib import Path
from threading import Lock, local

from lz4 import block


def _validate_frame_index(name, index, frame_count):
    if not 0 <= index < frame_count:
        raise IndexError(f"Frame index out of range: {name}[{index}] ({frame_count} frames)")


@dataclass(frozen=True)
class Track:
    frames: tuple
    ends: tuple
    scale: float
    offset: tuple

    def frame_at(self, elapsed_ms, loop=False):
        total = self.ends[-1]
        if loop:
            elapsed_ms %= total
        return min(len(self.frames) - 1, bisect_right(self.ends, elapsed_ms))


class MotionPack:
    def __init__(self, folder, *, stream=None):
        folder = Path(folder)
        index = json.loads((folder / "index.json").read_text("utf8"))
        if (not isinstance(index, dict) or not isinstance(index.get("tracks"), dict)
                or index["schema"] != 1 or index["size"] not in (256, 320, 384, 480)):
            raise ValueError("Unsupported motion pack")
        self.size = index["size"]
        self.live_tracks = tuple(index.get("live_tracks") or ())
        self._reader = local()
        self._bound_stream = stream
        self._stream_lock = Lock() if stream is not None else None
        self.path = folder / "frames.bin"
        self.tracks = {}
        length = os.fstat(stream.fileno()).st_size if stream is not None else self.path.stat().st_size
        for name, data in index["tracks"].items():
            frames = tuple(tuple(row) for row in data["frames"])
            if not frames:
                raise ValueError(f"Empty track: {name}")
            for pos, count, x, y, w, h, duration in frames:
                if (min(pos, count, x, y, w, h) < 0 or pos + count > length or
                        x + w > self.size or y + h > self.size or duration <= 0 or
                        bool(count) != bool(w * h)):
                    raise ValueError(f"Invalid index: {name}")
            self.tracks[name] = Track(frames, tuple(accumulate(row[-1] for row in frames)),
                                      data["scale"], tuple(data["offset"]))

    def close(self):
        stream = getattr(self, "_bound_stream", None)
        if stream is not None:
            self._bound_stream = None
            stream.close()

    @contextmanager
    def batch_reader(self):
        """Share a cursor only for synchronous reads on the calling thread."""
        if getattr(self, "_bound_stream", None) is not None or getattr(self._reader, "stream", None) is not None:
            yield
            return
        with self.path.open("rb") as stream:
            self._reader.stream = stream
            try:
                yield
            finally:
                del self._reader.stream

    def decode(self, name, index):
        frames = self.tracks[name].frames
        _validate_frame_index(name, index, len(frames))
        pos, count, _, _, w, h, _ = frames[index]
        if count == 0:
            return b""
        bound = getattr(self, "_bound_stream", None)
        if bound is not None:
            with self._stream_lock:
                bound.seek(pos)
                packed = bound.read(count)
        else:
            stream = getattr(self._reader, "stream", None)
            if stream is None:
                with self.path.open("rb") as source:
                    source.seek(pos)
                    packed = source.read(count)
            else:
                stream.seek(pos)
                packed = stream.read(count)
        if len(packed) != count:
            raise ValueError(f"Truncated frame block: {name}[{index}] ({len(packed)}/{count} bytes)")
        expected_size = w * h * 4
        try:
            raw = block.decompress(packed, uncompressed_size=expected_size)
        except block.LZ4BlockError as exc:
            raise ValueError(f"Invalid LZ4 frame block: {name}[{index}]") from exc
        if len(raw) != expected_size:
            raise ValueError(f"Wrong frame length: {name}[{index}] ({len(raw)}/{expected_size} bytes)")
        return raw


class FrameBuffer:
    """Call select/get from the owner thread; only decoding runs in the worker."""

    def __init__(self, pack, limit=16):
        self.pack = pack
        self.limit = max(0, min(limit, 16))
        self.ready = OrderedDict()
        self.jobs = {}
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cat-frame")
        self.track = None
        self._stream = None

    def _decode(self, name, index):
        # Only the single decoder thread owns this cursor. Other buffers and
        # direct self-test reads can share the same pack without racing seeks.
        if getattr(self.pack, "_bound_stream", None) is None and self._stream is None:
            self._stream = self.pack.path.open("rb", buffering=0)
            self.pack._reader.stream = self._stream
        return self.pack.decode(name, index)

    def select(self, name):
        self.track = name
        for job in self.jobs.values():
            job.cancel()
        # Running jobs may finish, but are no longer observed after this point.
        self.jobs.clear()
        self.ready.clear()

    def get(self, index):
        track = self.pack.tracks[self.track]
        _validate_frame_index(self.track, index, len(track.frames))
        try:
            for key, job in tuple(self.jobs.items()):
                if job.done():
                    del self.jobs[key]  # A failed future must not poison subsequent calls.
                    self.ready[key] = job.result()
            for key in range(index, min(index + 6, len(track.frames))):
                if key not in self.ready and key not in self.jobs and len(self.jobs) < 6:
                    self.jobs[key] = self.worker.submit(self._decode, self.track, key)
            value = self.ready.get(index)
            if value is not None:
                self.ready.move_to_end(index)
            return value
        finally:
            while len(self.ready) > self.limit:
                self.ready.popitem(last=False)

    def close(self):
        self.worker.shutdown(wait=True, cancel_futures=True)
        if self._stream is not None:
            self._stream.close()
        if getattr(self.pack, "_bound_stream", None) is not None:
            self.pack.close()

"""Presentation-only handoff from the last painted source pose."""
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path

TRANSITIONS = {("quota", "lift"): 86, ("land", "lift"): 83, ("lift", "land"): 67}


@dataclass(frozen=True)
class Entry:
    frame: int
    dx: float
    dy: float
    blend_ms: int

    def sample(self, progress, duration, start):
        weight = min(1, max(0, progress * duration / self.blend_ms))
        mix = weight * weight * (3 - 2 * weight)
        remainder = max(0, progress * duration - self.blend_ms)
        eased = min(1, remainder / max(1, duration - self.blend_ms))
        return start + eased * (duration - start), mix


class PoseEntries:
    def __init__(self, index, mapping):
        self.entries = {}
        if mapping is None:
            return
        index_path = Path(index)
        data = json.loads(Path(mapping).read_text("utf8"))
        if data["pack_index_sha256"] != sha256(index_path.read_bytes()).hexdigest():
            raise ValueError("Pose map does not match the motion pack")
        tracks = json.loads(index_path.read_text("utf8"))["tracks"]
        for key, ms in TRANSITIONS.items():
            source, dest = key
            rows = data["entries"][f"{source}:{dest}"]
            if len(rows) != len(tracks[source]["frames"]):
                raise ValueError(f"Wrong pose map size for {source}")
            entries = []
            for index, x, y in rows:
                if (type(index) is not int or not 0 <= index < len(tracks[dest]["frames"])
                        or not all(math.isfinite(a) and abs(a) <= .15 for a in (x, y))):
                    raise ValueError(f"Invalid pose map entry for {source}:{dest}")
                entries.append(Entry(index, x, y, ms))
            self.entries[key] = entries

    def find(self, previous, target):
        if previous is None:
            return None
        source, frame = previous
        rows = self.entries.get((source, target))
        return rows[frame] if rows else None

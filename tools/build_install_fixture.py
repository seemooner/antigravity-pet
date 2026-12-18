"""Generate a geometry-only motion pack for clean Windows install tests."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from lz4 import block
from PIL import Image, ImageDraw


TRACK_TIMING = {
    "idle": (96, 4000), "lift": (33, 550), "hold": (180, 3000), "land": (120, 2000),
    "quota": (312, 5200), "blink": (96, 4000), "ear_twitch": (120, 2000), "wave": (66, 2750),
    "pat": (120, 2000), "happy": (156, 2600), "shy": (144, 2400), "tail_glance": (197, 3283),
    "stretch": (288, 4800), "yawn": (192, 3200), "gaze_left": (72, 1200), "gaze_right": (72, 1200),
    "edge_enter_left": (21, 700), "edge_enter_right": (21, 700),
    "edge_peek_left": (78, 2600), "edge_peek_right": (78, 2600),
}


def build(folder):
    folder.mkdir(parents=True, exist_ok=False)
    width, height = 104, 144
    tile = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(tile)
    draw.rounded_rectangle((0, 0, width-1, height-1), radius=24, fill="#8668c4")
    draw.ellipse((35, 55, 69, 89), fill="#ffce7f")
    binary = block.compress(tile.tobytes(), store_size=False)
    (folder / "frames.bin").write_bytes(binary)
    tracks = {}
    for name, (count, total) in TRACK_TIMING.items():
        x = 108
        if name.startswith("edge_"):
            x = 0 if name.endswith("_left") else 320 - width
        frames = [
            [0, len(binary), x, 90 + i % 4, width, height,
             round(total * (i+1) / count) - round(total * i / count)]
            for i in range(count)
        ]
        tracks[name] = {"frames": frames, "scale": 1.0, "offset": [0, 0]}
    index = json.dumps({"schema": 1, "size": 320, "tracks": tracks}).encode("utf-8")
    (folder / "index.json").write_bytes(index)
    rows = {key: [[0, 0, 0]] * TRACK_TIMING[key.split(":")[0]][0]
            for key in ("quota:lift", "land:lift", "lift:land")}
    data = {"pack_index_sha256": sha256(index).hexdigest(), "entries": rows}
    (folder / "pose-transitions.json").write_text(json.dumps(data), encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]))

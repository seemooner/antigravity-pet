"""Build a seekable, independently compressed local media pack."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from lz4 import block
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.measure_media import frame_data

MEDIA = {
    "idle": "idle-fullbody.webp",
    "lift": "pickup-contour.webp",
    "hold": "drag.webp",
    "land": "landing-contour.webp",
    "quota": "quota-check.webp",
}

EXTRA_MEDIA = {
    "blink": "blink.webp",
    "ear_twitch": "ear-twitch.webp",
    "wave": "wave-hello-v5.webp",
    "pat": "pat.webp",
    "happy": "happy.webp",
    "shy": "tsundere-shy.webp",
    "tail_glance": "tail-glance.webp",
    "stretch": "stretch.webp",
    "yawn": "sleepy-yawn.webp",
    "gaze_left": "cursor-gaze-left.webp",
    "gaze_right": "cursor-gaze-right.webp",
    "edge_enter_left": "edge-dock-left.webp",
    "edge_enter_right": "edge-dock-right.webp",
    "edge_peek_left": "peek-left.webp",
    "edge_peek_right": "peek-right.webp",
}


def manifest_media(entry):
    if isinstance(entry, dict):
        if isinstance(entry.get("file"), str):
            yield entry
        for item in entry.values():
            yield from manifest_media(item)
    elif isinstance(entry, list):
        for item in entry:
            yield from manifest_media(item)

def build(source, output, size, *, full=False):
    catalog = json.loads((source / "素材清单.json").read_text("utf-8-sig"))
    display_by_file = {item["file"]: item for item in manifest_media(catalog)}
    media = MEDIA | EXTRA_MEDIA if full else MEDIA
    missing = [filename for filename in media.values()
               if filename not in display_by_file or not (source / filename).is_file()]
    if missing:
        raise ValueError(f"Missing media or manifest entries: {', '.join(missing)}")
    output.mkdir(parents=True, exist_ok=False)
    tracks = {}
    with (output / "frames.bin").open("xb") as store:
        for name, filename in media.items():
            path = source / filename
            display = display_by_file[filename]
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            frames = []
            with Image.open(path) as image:
                for index in range(image.n_frames):
                    image.seek(index)
                    image.load()
                    duration = image.info.get("duration", 0)
                    if not isinstance(duration, int) or duration <= 0:
                        raise ValueError(f"Invalid timing in {filename} frame {index}")
                    box, raw = frame_data(image, size)
                    payload = block.compress(raw, store_size=False) if raw else b""
                    frames.append([store.tell(), len(payload), *box, duration])
                    store.write(payload)
            tracks[name] = dict(frames=frames, scale=display.get("renderScale", 1),
                                offset=display.get("renderOffset", [0, 0]), source_sha256=digest)
    index = dict(schema=1, size=size, tracks=tracks)
    (output / "index.json").write_text(json.dumps(index, separators=(",", ":")), encoding="utf8")
    return {name: len(track["frames"]) for name, track in tracks.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", type=int, choices=(256, 320, 384, 480), default=320)
    parser.add_argument("--full", action="store_true", help="Encode all V0.2 tracks")
    args = parser.parse_args()
    print(build(args.source, args.output, args.size, full=args.full))

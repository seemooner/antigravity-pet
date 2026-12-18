"""Measure unchanged frame timing and independently decodable cropped RGBA blocks."""
import argparse
import json
from pathlib import Path
import time

from lz4 import block
from PIL import Image

SIZES = (256, 320, 384, 480)
SAMPLE = ("idle-fullbody", "drag", "quota-check", "peek-left")


def frame_data(frame, size):
    rgba = frame.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    bounds = rgba.getchannel("A").getbbox()
    if bounds is None:
        return (0, 0, 0, 0), b""
    x, y, right, bottom = bounds
    premultiplied = rgba.crop(bounds).convert("RGBa")
    return (x, y, right - x, bottom - y), premultiplied.tobytes()


def inspect(path, size):
    total = clear = retained = encoded = peak = duration = 0
    times = []
    with Image.open(path) as animation:
        frames = animation.n_frames
        for index in range(frames):
            animation.seek(index)
            animation.load()
            elapsed = animation.info.get("duration")
            if not isinstance(elapsed, int) or elapsed <= 0:
                raise ValueError(f"{path.name} frame {index} has no positive duration")
            duration += elapsed
            _, pixels = frame_data(animation, size)
            total += size * size * 4
            retained += len(pixels)
            clear += not pixels
            if not pixels:
                continue
            compressed = block.compress(pixels)
            encoded += len(compressed)
            peak = max(peak, len(pixels))
            start = time.perf_counter_ns()
            decoded = block.decompress(compressed)
            times.append((time.perf_counter_ns() - start) / 1000)
            if decoded != pixels:
                raise ValueError(f"{path.name} frame {index} did not round trip")
    times.sort()
    return dict(size=size, frames=frames, duration_ms=duration,
                original_rgba_bytes=total, cropped_rgba_bytes=retained,
                lz4_bytes=encoded, peak_frame_bytes=peak, transparent_frames=clear,
                decode_p95_us=round(times[min(len(times) - 1, (len(times) * 95 + 99) // 100 - 1)], 2)
                if times else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = {"scope": "Offline media benchmark, not Qt playback",
              "tracks": {name: [inspect(args.assets / f"{name}.webp", size) for size in SIZES]
                         for name in SAMPLE}}
    with args.report.open("x", encoding="utf8") as stream:
        json.dump(report, stream, indent=2)


if __name__ == "__main__":
    main()

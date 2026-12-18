"""Measure pose cuts at their on-screen scale and find compatible track entry frames."""
import argparse
from hashlib import sha256
from pathlib import Path
import json
import sys

from PIL import Image, ImageChops, ImageDraw, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack

PAIRS = {("quota", "lift"): 16, ("land", "lift"): 24, ("lift", "land"): 23}
SPOTS = (("quota", 224, "lift", 0), ("lift", 7, "land", 15), ("land", 35, "lift", 0))


def rendered_frame(pack, name, index, size):
    track = pack.tracks[name]
    _, _, x, y, w, h, _ = track.frames[index]
    output = Image.new("RGBA", (size, size))
    if not w or not h:
        return output
    image = Image.frombytes("RGBa", (w, h), pack.decode(name, index)).convert("RGBA")
    side = size * track.scale
    k = side / pack.size
    frame = image.resize((max(1, round(w * k)), max(1, round(h * k))), Image.Resampling.LANCZOS)
    output.paste(frame, (round((size-side)/2 + size*track.offset[0] + x*k),
                         round(size-side + size*track.offset[1] + y*k)))
    return output


def on_background(image):
    return Image.alpha_composite(Image.new("RGBA", image.size, "#242130"), image).convert("RGB")


def head(image):
    alpha = image.getchannel("A").point(lambda x: 255 if x >= 40 else 0)
    first = alpha.getbbox()
    if first is None:
        return image.width / 2, image.height / 2
    height = max(1, round((first[3] - first[1]) * .18))
    box = alpha.crop((0, first[1], image.width, first[1] + height)).getbbox()
    return (box[0] + box[2]) / 2, first[1]


def aligned_mix(old, new, dx, dy, amount):
    # PIL's affine transform asks for source coordinates, hence reversed signs.
    def moved(image, x, y):
        return image.transform(image.size, Image.Transform.AFFINE, (1, 0, -x, 0, 1, -y),
                               Image.Resampling.BILINEAR)
    a = moved(old, dx * amount, dy * amount)
    b = moved(new, -dx * (1 - amount), -dy * (1 - amount))
    return Image.blend(on_background(a), on_background(b), amount)


def error(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def audit(folder, output):
    pack = MotionPack(folder)
    groups = {}
    anchors = {}
    for source, dest in PAIRS:
        for name in (source, dest):
            if name not in groups:
                frames = [rendered_frame(pack, name, i, 256)
                          for i in range(len(pack.tracks[name].frames))]
                groups[name] = [on_background(f) for f in frames]
                anchors[name] = [head(f) for f in frames]
    mapping = {}
    for (source, dest), limit in PAIRS.items():
        candidates = groups[dest][:limit]
        entries = []
        for index, frame in enumerate(groups[source]):
            target = min(range(len(candidates)), key=lambda i: error(frame, candidates[i]))
            x, y = anchors[source][index]
            to_x, to_y = anchors[dest][target]
            entries.append([target, round((to_x-x)/256, 5), round((to_y-y)/256, 5)])
        mapping[f"{source}:{dest}"] = entries
    metadata = {"pack_index_sha256": sha256((folder / "index.json").read_bytes()).hexdigest(),
                "entries": mapping}
    output.mkdir(parents=True, exist_ok=True)
    (output / "pose-transitions.json").write_text(json.dumps(metadata, separators=(",", ":")), "utf8")
    montage = Image.new("RGB", (5 * 256, len(SPOTS) * 284), "#242130")
    captions = ImageDraw.Draw(montage)
    results = []
    for row, (source, index, dest, baseline) in enumerate(SPOTS):
        target, dx, dy = mapping[f"{source}:{dest}"][index]
        from_image = rendered_frame(pack, source, index, 256)
        to_image = rendered_frame(pack, dest, target, 256)
        old, cut, new = [on_background(f) for f in (from_image, rendered_frame(pack, dest, baseline, 256), to_image)]
        ramp = [aligned_mix(from_image, to_image, dx * 256, dy * 256, amount)
                for amount in (0, .15625, .5, .84375, 1)]
        results.append({"source": [source, index], "baseline": [dest, baseline], "entry": [dest, target],
                        "direct_cut_mae": round(error(old, cut), 2),
                        "matched_cut_mae": round(error(old, new), 2),
                        "bridge_max_step_mae": round(max(error(a,b) for a,b in zip(ramp,ramp[1:])), 2)})
        for col, (frame, label) in enumerate(zip([old, cut, new, ramp[1], ramp[3]],
                [f"{source} {index}", f"old entry {baseline}", f"matched pose {target}", "early bridge", "late bridge"])):
            xy = (col * 256, row * 284)
            montage.paste(frame, xy)
            captions.text((xy[0]+8, xy[1]+259), label, fill="white")
    montage.save(output / "transition-audit.png")
    (output / "pixel-cuts.json").write_text(json.dumps(results, indent=2), "utf8")
    print(json.dumps(results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    audit(args.pack, args.output)

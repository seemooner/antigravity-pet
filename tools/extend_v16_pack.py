"""Build V1.6 clips, preserving original frame ordering for the pose maps."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

from lz4 import block
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.measure_media import frame_data
from transitions import PoseEntries
from motion import MotionPack

CLIPS = {"desk": ("desk", 4800), "rub": ("rub", 3200),
         "drink": ("drink", 4000), "wave_both": ("wave", 3600)}
RC2 = {"desk": ("desk", 7600), "stretch_rub": ("rub", 7600),
       "drink": ("drink", 5600), "wave_both": ("wave", 4200)}


def extend(base, clips, dest, *, rc2=False):
    PoseEntries(base/"index.json", base/"pose-transitions.json")
    index = json.loads((base/"index.json").read_text("utf8"))
    pose = json.loads((base/"pose-transitions.json").read_text("utf8"))
    tracks = index["tracks"]
    if (set(CLIPS) | set(RC2)).intersection(tracks) or index["size"] != 320:
        raise ValueError("Expected the 320px pre-V1.6 pack")
    dest.mkdir(parents=True, exist_ok=False)
    added = RC2 if rc2 else CLIPS
    if rc2:
        del tracks["stretch"]
        with (base/"frames.bin").open("rb") as old, (dest/"frames.bin").open("xb") as new:
            for track in tracks.values():
                for row in track["frames"]:
                    old.seek(row[0])
                    row[0] = new.tell()
                    data = old.read(row[1])
                    if len(data) != row[1]:
                        raise ValueError("Incomplete base pack")
                    new.write(data)
    else:
        shutil.copyfile(base/"frames.bin", dest/"frames.bin")
    with (dest/"frames.bin").open("ab") as store:
        for name, (source, length) in added.items():
            path = clips/(source+".webp")
            frames = []
            with Image.open(path) as seq:
                for i in range(seq.n_frames):
                    seq.seek(i)
                    seq.load()
                    duration = seq.info["duration"]
                    box, raw = frame_data(seq, index["size"])
                    if not raw or duration not in (33, 34):
                        raise ValueError((name, i, duration))
                    payload = block.compress(raw, store_size=False)
                    frames.append([store.tell(), len(payload), *box, duration])
                    store.write(payload)
            if sum(row[-1] for row in frames) != length:
                raise ValueError(name)
            # Same 720px body rig and eye line as the pat track.
            tracks[name] = dict(frames=frames, scale=tracks["pat"]["scale"],
                                offset=tracks["pat"]["offset"],
                                source_sha256=sha256(path.read_bytes()).hexdigest())
    (dest/"index.json").write_text(json.dumps(index, separators=(",", ":")), "utf8")
    pose["pack_index_sha256"] = sha256((dest/"index.json").read_bytes()).hexdigest()
    (dest/"pose-transitions.json").write_text(json.dumps(pose), "utf8")
    PoseEntries(dest/"index.json", dest/"pose-transitions.json")
    pack = MotionPack(dest)
    for name in added:
        for i in range(len(pack.tracks[name].frames)):
            pack.decode(name, i)
        print(name, len(pack.tracks[name].frames), pack.tracks[name].ends[-1])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    for arg in ("base", "clips", "dest"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--rc2", action="store_true")
    extend(**vars(parser.parse_args()))

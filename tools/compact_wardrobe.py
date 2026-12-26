"""Build only raster tracks; live poses inherit their timings from the base pack."""
from pathlib import Path
import hashlib
import json
import sys
from lz4 import block

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from motion import MotionPack
from costume_motion import RIGGED
from wardrobe import STYLES, costume_pack


def compact(source, target, base):
    target.mkdir(parents=True)
    src = costume_pack(source, base)
    index = json.loads((source/"index.json").read_text("utf8"))
    if any(src.tracks[n].ends != base.tracks[n].ends for n in base.tracks):
        raise ValueError("Costume durations differ from base")
    index["live_tracks"] = sorted(RIGGED)
    for name in RIGGED:
        index["tracks"].pop(name, None)
    seen = {}
    with (target/"frames.bin").open("xb") as stream:
        for name, track in index["tracks"].items():
            for i, row in enumerate(track["frames"]):
                raw = src.decode(name, i)
                digest = hashlib.sha256(raw).digest()
                if digest not in seen:
                    data = block.compress(raw, mode="high_compression", compression=4,
                                          store_size=False) if raw else b""
                    seen[digest] = stream.tell(), len(data)
                    stream.write(data)
                row[:2] = seen[digest]
    (target/"index.json").write_text(json.dumps(index,separators=(",",":")), "utf8")
    check = costume_pack(target,base)
    for name, track in src.tracks.items():
        if check.tracks[name].ends != track.ends:
            raise ValueError(name)
        if name not in RIGGED:
            for i in range(len(track.frames)):
                if src.decode(name,i) != check.decode(name,i):
                    raise ValueError((name,i))
    print(source.name,len(seen), "unique blocks", (target/"frames.bin").stat().st_size)


if __name__ == "__main__":
    base = MotionPack(sys.argv[1])
    for key in STYLES:
        compact(root/"out"/"v19-polish"/key,Path(sys.argv[2])/"v19-polish"/key,base)

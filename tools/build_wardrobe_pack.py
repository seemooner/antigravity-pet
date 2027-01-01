"""Build reproducible v1 archives from compact assets."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from costume_paths import STYLES, members


def build(assets, out, costume=None):
    keys = [costume] if costume else sorted(STYLES)
    suffix = "-" + costume if costume else ""
    path = out / f"AntigravityPet-WardrobePack-v1{suffix}.zip"
    out.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=1) as archive:
        for name in ["manifest.json", "notices/CHARACTER.md", *sorted(n for k in keys for n in members(k))]:
            info = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = ZIP_DEFLATED
            info.compress_level = 1
            with archive.open(info, "w") as target:
                if name == "manifest.json":
                    target.write(json.dumps(dict(format=1, costumes=keys), sort_keys=True).encode())
                else:
                    source = ROOT / "packaging/CHARACTER.md" if name.startswith("notices/") else assets / name
                    with source.open("rb") as stream:
                        shutil.copyfileobj(stream, target, 1024 * 1024)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--costume", choices=STYLES)
    args = parser.parse_args()
    print(build(args.assets, args.out, args.costume))

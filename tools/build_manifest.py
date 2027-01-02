"""Snapshot build inputs without embedding local paths or user data."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys
from importlib.metadata import version


ASSET_SPEC = json.loads((Path(__file__).resolve().parents[1] /
                         "packaging/asset-layouts.json").read_text("utf8"))


def profile_for(release, layout=None):
    number = tuple(map(int, release.removesuffix("-local").split(".")))
    if layout == "core-v1" and number >= (2, 7, 0):
        return next(p for p in ASSET_SPEC["profiles"] if p["id"] == layout)
    profile = next(profile for profile in ASSET_SPEC["profiles"] if not profile.get("optional")
                   if number >= tuple(map(int, profile["since"].split("."))))
    if layout is not None and layout != profile["id"]:
        raise ValueError(f"Asset layout mismatch for {release}: expected {profile['id']}, got {layout!r}")
    return profile


def hashes(paths, root):
    result = {}
    for path in sorted(paths):
        with path.open("rb") as stream:
            result[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def snapshot(assets, release, layout=None, *, wardrobe_root=None, channel="stable"):
    if channel not in ("stable", "beta"):
        raise ValueError("Invalid release channel")
    root = Path.cwd()
    sources = [p for pattern in ("*.py", "branding/*", "installer/*", "tools/build_release.py", "requirements*.txt", "packaging/*.*", "packaging/qt-*/*", "tools/sign_candidate.ps1",
                                  "tools/build_wardrobe_pack.py", "tools/compact_wardrobe.py", "tools/rig_v19_r5.py", "tools/build_v05.ps1", "tools/build_manifest.py",
                                  "tools/package_zip.py", "tools/collect_runtime_notices.py") for p in root.glob(pattern) if p.is_file()]
    profile = profile_for(release, layout)
    names = ASSET_SPEC["base_files"] + (ASSET_SPEC["wardrobe_files"] if profile["wardrobe"] else [])
    asset_hashes = hashes([assets / name for name in names], assets)
    extra = {}
    if layout == "core-v1":
        if wardrobe_root is None:
            raise ValueError("Core requires a trusted wardrobe root")
        extra["wardrobe_assets"] = hashes([wardrobe_root / n for n in ASSET_SPEC["wardrobe_files"]], wardrobe_root)
    return dict(version=release, channel=channel, asset_layout=profile["id"], python=platform.python_version(),
                packages={p: version(p) for p in ("PyInstaller", "PySide6-Essentials", "shiboken6", "lz4", "tzdata")},
                sources=hashes(sources, root),
                assets=asset_hashes, **extra)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--profile-for":
        print(json.dumps(profile_for(sys.argv[2])))
        sys.exit()
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", type=Path)
    parser.add_argument("release")
    parser.add_argument("output", type=Path)
    parser.add_argument("--layout", choices=[profile["id"] for profile in ASSET_SPEC["profiles"]])
    parser.add_argument("--channel", choices=("stable", "beta"), default="stable")
    parser.add_argument("--wardrobe-root", type=Path)
    args = parser.parse_args()
    data = snapshot(args.assets, args.release, args.layout, wardrobe_root=args.wardrobe_root, channel=args.channel)
    target = args.output
    if target.exists():
        previous = json.loads(target.read_text("utf8"))
        if isinstance(previous, dict):
            previous.setdefault("channel", "stable")
        if previous != data:
            raise SystemExit("Build inputs changed during freeze")
    target.write_text(json.dumps(data, indent=2, sort_keys=True), "utf8")

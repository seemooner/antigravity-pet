"""Snapshot build inputs without embedding local paths or user data."""
import hashlib
import json
from pathlib import Path
import platform
import sys
from importlib.metadata import version


def hashes(paths, root):
    result = {}
    for path in sorted(paths):
        with path.open("rb") as stream:
            result[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def snapshot(assets, release):
    root = Path.cwd()
    sources = [p for pattern in ("*.py", "branding/*", "installer/*", "tools/build_release.py", "requirements*.txt", "packaging/*.*", "packaging/qt-*/*", "tools/sign_candidate.ps1",
                                  "tools/compact_wardrobe.py", "tools/rig_v19_r5.py", "tools/build_v05.ps1", "tools/build_manifest.py",
                                  "tools/package_zip.py", "tools/collect_runtime_notices.py") for p in root.glob(pattern) if p.is_file()]
    extra = {}
    if release in ("1.9.0-local","1.9.1-local","2.0.0-local","2.0.1"):
        folder = assets if (assets/"v19-polish").exists() else root/"out"
        paths = [folder/"v19-polish"/s/f for s in ("rainbow","carbon","volt","soda")
                 for f in ("frames.bin","index.json")]
        extra = hashes(paths+[folder/"v19-poses"/f"{i}.png" for i in range(4)], folder)
    return dict(version=release, python=platform.python_version(),
                packages={p: version(p) for p in ("PyInstaller", "PySide6-Essentials", "shiboken6", "lz4", "tzdata")},
                sources=hashes(sources, root),
                assets=hashes([assets / name for name in
                               ("frames.bin", "index.json", "pose-transitions.json")], assets) | extra)


if __name__ == "__main__":
    assets, release, output = sys.argv[1:]
    data = snapshot(Path(assets), release)
    target = Path(output)
    if target.exists() and json.loads(target.read_text("utf8")) != data:
        raise SystemExit("Build inputs changed during freeze")
    target.write_text(json.dumps(data, indent=2, sort_keys=True), "utf8")

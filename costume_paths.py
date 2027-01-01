from pathlib import Path
import sys

ROOT = (Path(sys.executable).parent / "assets" if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent / "out")

import ctypes
from hashlib import sha256
import json
import os
import re
import stat

STYLES = dict(rainbow=0, carbon=1, volt=2, soda=3)
BASE = {"frames.bin", "index.json", "pose-transitions.json"}


def members(key):
    return (f"v19-poses/{STYLES[key]}.png", f"v19-polish/{key}/index.json",
            f"v19-polish/{key}/frames.bin")


FILES = {item for key in STYLES for item in members(key)}


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key")
    return result


def hashes(data, names):
    if (not isinstance(data, dict) or data.keys() != names or
            any(not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v) for v in data.values())):
        raise ValueError("Invalid asset hashes")
    return data


def anchors(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid manifest")
    layout = data.get("asset_layout")
    if layout == "core-v1":
        hashes(data.get("assets"), BASE)
        return hashes(data.get("wardrobe_assets"), FILES)
    if layout == "wardrobe-v1" and "wardrobe_assets" not in data:
        table = hashes(data.get("assets"), BASE | FILES)
        return {name: table[name] for name in FILES}
    raise ValueError("Unsupported wardrobe layout")


def user_wardrobe_root(preferences=None):
    path = getattr(preferences, "path", None)
    if path:
        return Path(path).absolute().parent / "wardrobe"
    return Path(os.environ["LOCALAPPDATA"]) / "AntigravityPet" / "wardrobe"


def local(path, *, directory=False, missing=False):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected absolute path")
    if os.name == "nt":
        if (not re.fullmatch("[a-zA-Z]:", path.drive) or
                any(":" in p or p.endswith((" ", ".")) for p in path.parts[1:]) or
                ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3):
            raise ValueError("Fixed local drive required")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if missing:
                return None
            raise
        kind = stat.S_ISDIR if directory or part != path else stat.S_ISREG
        if not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Unsafe resource path")
    return info


def identity(path):
    info = local(path, directory=True)
    return info.st_dev, info.st_ino


def isolate(root, installed):
    local(root, directory=True, missing=True)
    local(installed, directory=True, missing=True)
    a, b = root.resolve(), installed.resolve()
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError("Wardrobe overlaps installation")
    if root.exists() and installed.exists():
        ident = identity(root)
        if ident[1] and ident == identity(installed):
            raise ValueError("Aliased asset roots")


def active(root, installed=ROOT):
    isolate(root, installed)
    path = root / "active.json"
    if local(path, missing=True) is None:
        return {}
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Oversized index")
    doc = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    if (not isinstance(doc, dict) or doc.keys() != {"format", "costumes"}
            or type(doc["format"]) is not int or doc["format"] != 1
            or not isinstance(doc["costumes"], dict) or not doc["costumes"].keys() <= STYLES.keys()
            or any(not isinstance(v, str) or not re.fullmatch("[0-9a-f]{32}", v)
                   for v in doc["costumes"].values())):
        raise ValueError("Invalid wardrobe index")
    return doc["costumes"]


def open_locked_readonly(path):
    """Open a local regular file with a read-only handle denying write/delete on Windows."""
    local(path)
    if os.name != "nt":
        return Path(path).open("rb", buffering=0)
    from ctypes import wintypes
    import msvcrt
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    # GENERIC_READ | FILE_SHARE_READ (deny write/delete) | OPEN_EXISTING
    handle = kernel32.CreateFileW(str(path), 0x80000000, 0x00000001, None, 3, 0x80, None)
    invalid = ctypes.c_void_p(-1).value
    if not handle or handle == invalid:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except Exception:
        kernel32.CloseHandle(handle)
        raise
    try:
        return os.fdopen(fd, "rb", buffering=0)
    except Exception:
        os.close(fd)
        raise


def stream_digest(stream):
    stream.seek(0)
    h = sha256()
    while chunk := stream.read(1024 * 1024):
        h.update(chunk)
    stream.seek(0)
    return h.hexdigest()

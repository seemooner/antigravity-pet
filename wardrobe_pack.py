"""Offline wardrobe v1. Stage privately, publish only the index under a profile lock."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import struct
from threading import Event
from uuid import uuid4
import zipfile
import zlib

import costume_paths as cp
from motion import MotionPack

MIB = 1024 * 1024
LIMIT = 650 * MIB
META = {"manifest.json", "notices/CHARACTER.md"}
MANAGED = ".managed.json"
RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def require(ok):
    if not ok:
        raise ValueError("造型包格式或内容无效")


def checkpoint(cancel):
    if cancel.is_set():
        raise InterruptedError("导入已取消")


def inspect_zip(stream):
    # Reject ZIP64 and bound central-directory parsing before ZipFile touches the stream.
    st = os.fstat(stream.fileno())
    require(stat.S_ISREG(st.st_mode) and 22 <= st.st_size <= LIMIT)
    file_size = st.st_size
    if file_size >= 42:
        stream.seek(file_size - 42)
        require(stream.read(4) != b"PK\x06\x07")
    stream.seek(file_size - 22)
    magic, disk, start, entries, total, length, offset, comment = struct.unpack("<4s4H2IH", stream.read(22))
    require(magic == b"PK\x05\x06" and disk == start == comment == 0 and 1 <= entries == total <= 20
            and 0 < length <= 128 * 1024 and offset + length == file_size - 22)
    # Walk the bounded central directory directly to reject ZIP64 sentinels/extra fields pre-ZipFile.
    stream.seek(offset)
    cd = stream.read(length)
    require(len(cd) == length)
    pos = 0
    for _ in range(total):
        require(pos + 46 <= length and cd[pos:pos + 4] == b"PK\x01\x02")
        flags, method, _, _, _, csize, usize, nlen, xlen, clen, dstart, _, _, hdr_off = struct.unpack_from(
            "<HHHHIIIHHHHHII", cd, pos + 8)
        require(method in (0, 8) and not (flags & ~0x806)
                and csize != 0xFFFFFFFF and usize != 0xFFFFFFFF
                and hdr_off != 0xFFFFFFFF and dstart != 0xFFFF and dstart == 0
                and csize <= LIMIT and usize <= LIMIT and hdr_off < offset)
        extra_start = pos + 46 + nlen
        extra_end = extra_start + xlen
        entry_end = extra_end + clen
        require(entry_end <= length)
        epos = extra_start
        while epos < extra_end:
            require(epos + 4 <= extra_end)
            hid, hlen = struct.unpack_from("<HH", cd, epos)
            require(hid != 0x0001 and epos + 4 + hlen <= extra_end)
            epos += 4 + hlen
        pos = entry_end
    require(pos == length)
    with zipfile.ZipFile(stream) as archive:
        items = archive.infolist()
        require(len(items) == total)
        names = set()
        for item in items:
            name = item.orig_filename
            require(name == item.filename and name in META | cp.FILES and name not in names
                    and item.compress_type in (0, 8) and not item.flag_bits & ~0x806
                    and not item.external_attr & 0x410
                    and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG))
            names.add(name)
            with archive.open(item):
                pass  # Check local header names and overlapping ranges.
        require(META <= names)
        return items


def blocks(stream, item, cancel):
    stream.seek(item.header_offset)
    header = stream.read(30)
    require(len(header) == 30 and header[:4] == b"PK\x03\x04")
    flags, method = struct.unpack_from("<HH", header, 6)
    require(flags == item.flag_bits and method == item.compress_type)
    name_len, extra = struct.unpack_from("<HH", header, 26)
    require(stream.read(name_len) == item.filename.encode("ascii"))
    stream.seek(extra, 1)
    remaining = item.compress_size
    decoder = zlib.decompressobj(-15) if method else None
    while remaining:
        checkpoint(cancel)
        data = stream.read(min(MIB, remaining))
        require(data)
        remaining -= len(data)
        if not decoder:
            yield data
        else:
            while data:
                checkpoint(cancel)
                yield decoder.decompress(data, MIB)
                require(not decoder.unused_data)
                data = decoder.unconsumed_tail
    require(not decoder or decoder.eof)


def unpack(path, dest, trusted, cancel):
    require(cp.local(path).st_size <= LIMIT)
    cp.hashes(trusted, cp.FILES)
    total = 0
    with path.open("rb") as stream:
        items = inspect_zip(stream)
        metadata = {}
        for item in items:
            name = item.filename
            cap = 65536 if name in META else (200 if name.endswith("frames.bin") else 16) * MIB
            require(0 < item.file_size <= cap)
            target = dest / name
            cp.local(target, missing=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            cp.local(target.parent, directory=True)
            size = crc = 0
            digest = sha256()
            with target.open("xb") as output:
                for chunk in blocks(stream, item, cancel):
                    size += len(chunk)
                    total += len(chunk)
                    require(size <= cap and total <= LIMIT)
                    crc = zlib.crc32(chunk, crc)
                    digest.update(chunk)
                    output.write(chunk)
            require(size == item.file_size and crc == item.CRC)
            if name in META:
                metadata[name] = target.read_bytes()
            else:
                require(digest.hexdigest() == trusted[name])
    doc = json.loads(metadata["manifest.json"].decode("utf8"), object_pairs_hook=cp.unique)
    require(isinstance(doc, dict) and doc.keys() == {"format", "costumes"}
            and type(doc["format"]) is int and doc["format"] == 1)
    keys = doc["costumes"]
    require(isinstance(keys, list) and keys and all(isinstance(k, str) and k in cp.STYLES for k in keys)
            and len(keys) == len(set(keys)) and metadata["notices/CHARACTER.md"].strip())
    require({i.filename for i in items} == META | {name for key in keys for name in cp.members(key)})
    return keys


def _managed_costumes(folder, expected_rev=None):
    marker = folder / MANAGED
    if cp.local(marker, missing=True) is None:
        return None
    with marker.open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        return None
    doc = json.loads(raw.decode("utf8"), object_pairs_hook=cp.unique)
    if (not isinstance(doc, dict) or doc.keys() != {"format", "revision", "costumes"}
            or type(doc["format"]) is not int or doc["format"] != 1
            or doc["revision"] != folder.name
            or (expected_rev is not None and doc["revision"] != expected_rev)):
        return None
    keys = doc["costumes"]
    if not isinstance(keys, list) or not keys or any(k not in cp.STYLES for k in keys) or len(keys) != len(set(keys)):
        return None
    return tuple(keys)


def cleanup(folder, *, expected_rev=None):
    # Never delete unmanaged directories, unknown files, junctions, or user additions.
    try:
        cp.local(folder, directory=True)
        keys = _managed_costumes(folder, expected_rev=expected_rev)
        if not keys:
            return
        owned = META | {MANAGED} | {name for key in keys for name in cp.members(key)}
        for name in owned:
            path = folder / name
            if cp.local(path, missing=True):
                path.unlink()
        for name in [*("v19-polish/" + k for k in keys), "v19-polish", "v19-poses", "notices", ""]:
            path = folder / name
            if cp.local(path, directory=True, missing=True):
                path.rmdir()
    except (OSError, ValueError):
        pass  # A retained obsolete version is safer than deleting unrelated files.


def check_unlocked(path):
    if os.name != "nt":
        return
    import ctypes as ct
    from ctypes import wintypes as w
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    handle = create(str(path), 0x10000, 7, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    kernel.CloseHandle(w.HANDLE(handle))


class Update:
    def __init__(self, root, installed, trusted, base_dir):
        self.root, self.installed = root, installed
        self.trusted, self.base_dir = trusted, base_dir
        self.cancel = Event()
        self.lock = self.stage = None
        self.revision = uuid4().hex
        self.states = {}

    def acquire(self):
        cp.isolate(self.root, self.installed)
        self.root.mkdir(parents=True, exist_ok=True)
        self.identity = cp.identity(self.root)
        path = self.root / ".lock"
        cp.local(path, missing=True)
        self.lock = path.open("a+b")
        if os.name == "nt":
            import msvcrt
            self.lock.seek(0)
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.old = cp.active(self.root, self.installed)
        self.versions = self.root / "versions"
        cp.local(self.versions, directory=True, missing=True)
        self.versions.mkdir(exist_ok=True)
        self.versions_id = cp.identity(self.versions)

    def prepare(self, archive=None, remove=()):
        from wardrobe import asset_digest, decode_costume, file_state
        try:
            self.acquire()
            self.new = self.old.copy()
            if archive is None:
                require(remove and set(remove) <= self.old.keys())
                self.changed = set(remove)
                for key in remove:
                    del self.new[key]
            else:
                folder = self.versions / self.revision
                folder.mkdir()
                self.stage = folder
                self.changed = set(unpack(archive, folder, self.trusted, self.cancel))
                marker = folder / MANAGED
                with marker.open("x", encoding="utf8") as stream:
                    json.dump(dict(format=1, revision=self.revision, costumes=sorted(self.changed)),
                              stream, sort_keys=True)
                base = MotionPack(self.base_dir)
                for key in self.changed:
                    checkpoint(self.cancel)
                    names = cp.members(key)
                    for name in names:
                        file = folder / name
                        self.states[file] = file_state(file)
                        with cp.open_locked_readonly(file) as handle:
                            require(cp.stream_digest(handle) == self.trusted[name])
                    decoded = decode_costume(base, folder / "v19-polish" / key, folder / names[0])
                    if isinstance(decoded, tuple) and decoded and hasattr(decoded[0], "close"):
                        decoded[0].close()
                    self.new[key] = self.revision
            checkpoint(self.cancel)
            return self
        except Exception:
            self.close()
            raise

    def close(self):
        try:
            self._cleanup_stage()
        finally:
            if self.lock:
                self.lock.close()
                self.lock = None

    def _cleanup_stage(self):
        if self.stage:
            if cp.identity(self.root) == self.identity and cp.identity(self.versions) == self.versions_id:
                cleanup(self.stage, expected_rev=self.revision)
                try:
                    if cp.local(self.stage, directory=True, missing=True):
                        self.stage.rmdir()
                except (OSError, ValueError):
                    pass
            self.stage = None

    def publish(self):
        path = self.root / "active.json"
        temporary = self.root / (self.revision + ".tmp")
        with temporary.open("x", encoding="utf8") as stream:
            try:
                json.dump(dict(format=1, costumes=self.new), stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                cp.local(path, missing=True)
                os.replace(temporary, path)
            finally:
                stream.close()
                if temporary.exists():
                    temporary.unlink()

    def commit(self, pet):
        try:
            self._commit(pet)
        finally:
            self.close()

    def _commit(self, pet):
        from wardrobe import file_state, wear, _source, RESOURCE_ERRORS
        prefs = pet.preferences
        options = prefs.options
        worn = pet.costume
        old_match = getattr(pet, "costume_accent", None) is not None
        source = getattr(pet, "costume_source", None)
        reset = worn in self.changed and source and source[0] == "external"
        saved = options.costume in self.changed and options.costume in self.old
        if saved and worn == options.costume:
            saved = not source or source[0] != "builtin"
        elif saved:
            # A different preview need not invalidate an installed, saved outfit.
            try:
                _source(pet, options.costume, False)
            except RESOURCE_ERRORS:
                pass
            else:
                saved = False
        snapshot = prefs.settings_snapshot()
        attempted = False
        try:
            checkpoint(self.cancel)
            require(self.lock and cp.identity(self.root) == self.identity
                    and cp.identity(self.versions) == self.versions_id
                    and cp.active(self.root, self.installed) == self.old)
            for p, state in self.states.items():
                require(file_state(p) == state)
                rel = p.relative_to(self.stage).as_posix()
                with cp.open_locked_readonly(p) as handle:
                    require(cp.stream_digest(handle) == self.trusted[rel])
            if reset:
                require(wear(pet, "original", options.match_colors))
            if saved:
                attempted = True
                require(prefs.save(replace(options, costume="original")))
            for key in self.changed & self.old.keys():
                for name in cp.members(key):
                    path = self.versions / self.old[key] / name
                    if cp.local(path, missing=True):
                        check_unlocked(path)
            checkpoint(self.cancel)
            self.publish()
            self.stage = None
        except Exception:
            restored = not attempted or prefs.restore_settings(snapshot)
            if reset and pet.costume != worn:
                restored = wear(pet, worn, old_match) and restored
            if not restored:
                raise RuntimeError("还原造型或偏好失败")
            raise
        # Reclaim only revisions explicitly retired from old -> new with verified managed markers.
        try:
            retired = set(self.old.values()) - set(self.new.values())
            for rev in retired:
                folder = self.versions / rev
                if cp.local(folder, directory=True, missing=True):
                    cleanup(folder, expected_rev=rev)
        except (OSError, ValueError):
            pass
        pet._cards = {}
        pet._verified_costumes = {}


def _check_probe_filename(path):
    cp.local(path, missing=True)
    require(path.name and path.stem.casefold() not in RESERVED_NAMES)


def import_report(args, pet_type, preferences_type):
    from wardrobe import ROOT, costume_status, trusted_assets, wear
    profile = args.preferences.absolute()
    report = args.import_report.absolute()
    probe_dir = profile.parent
    cp.local(probe_dir, directory=True)
    _check_probe_filename(profile)
    _check_probe_filename(report)
    daily = cp.user_wardrobe_root().parent.resolve()
    require(not probe_dir.resolve().is_relative_to(daily))
    require(report.parent == probe_dir and report.name.casefold() != profile.name.casefold()
            and not any(probe_dir.iterdir()))
    prefs = preferences_type(profile)
    root = cp.user_wardrobe_root(prefs)
    pet = pet_type(MotionPack(args.pack), preferences=prefs, persist_position=False)

    def sources():
        result = {"original": "builtin"}
        for key in cp.STYLES:
            status = costume_status(pet, key)
            result[key] = pet._verified_costumes[key][0] if status == "available" else status
        return result

    try:
        data = dict(before=sources())
        job = Update(root, ROOT, trusted_assets(pet), args.pack)
        job.prepare(args.import_wardrobe_pack.absolute()).commit(pet)
        data["after"] = sources()
        require(all(data["after"][key] in {"external", "builtin"} for key in job.changed))
        if args.probe_wardrobe_removal:
            key = next(k for k in job.changed if data["after"][k] == "external")
            require(wear(pet, key, True) and prefs.save(replace(prefs.options, costume=key)))
            Update(root, ROOT, None, args.pack).prepare(remove=job.changed).commit(pet)
            require(pet.costume == prefs.options.costume == "original" and not cp.active(root, ROOT))
            data.update(removed=sources(), worn=pet.costume)
        with report.open("x", encoding="utf8") as stream:
            json.dump(data, stream)
        return 0
    finally:
        pet.close()

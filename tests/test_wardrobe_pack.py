from pathlib import Path
import shutil
from PySide6.QtGui import QImage
from test_placement import PetFixture
import profile_backup
import wardrobe
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo
from dataclasses import replace

import costume_paths as cp
import wardrobe_pack as wp
from tools.build_wardrobe_pack import build
from pet_preferences import Preferences
from diagnostics import digest


class OfflinePack(TestCase):
    def setUp(self):
        self.dir = d = Path(self.enterContext(TemporaryDirectory()))
        self.root = d / "profile/wardrobe"
        self.installed = d / "assets"
        for name in cp.FILES:
            path = self.installed / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        self.trusted = {n: digest(self.installed / n) for n in cp.FILES}
        self.archive = build(self.installed, d, "carbon")
        self.pet = SimpleNamespace(preferences=Preferences(d / "profile/test.ini"), costume="original")
        self.enterContext(patch("wardrobe.decode_costume"))
        self.enterContext(patch("wardrobe_pack.MotionPack"))

    def update(self):
        return wp.Update(self.root, self.installed, self.trusted, None)

    def test_reproducible_and_merge(self):
        other = build(self.installed, self.dir / "copy", "carbon")
        self.assertEqual(digest(self.archive), digest(other))
        self.update().prepare(self.archive).commit(self.pet)
        before = cp.active(self.root, self.installed)
        self.update().prepare(build(self.installed, self.dir, "volt")).commit(self.pet)
        self.assertEqual(cp.active(self.root, self.installed)["carbon"], before["carbon"])
        self.update().prepare(remove=["carbon"]).commit(self.pet)
        self.assertEqual(set(cp.active(self.root, self.installed)), {"volt"})

    def test_lock_and_cancel(self):
        job = self.update().prepare(self.archive)
        self.addCleanup(job.close)
        with self.assertRaises(OSError):
            self.update().prepare(self.archive)
        job.cancel.set()
        with self.assertRaises(InterruptedError):
            job.commit(self.pet)
        self.assertFalse(cp.active(self.root, self.installed))
        self.assertFalse(list((self.root / "versions").iterdir()))

    def test_bad_hash_and_replaced_stage(self):
        job = self.update().prepare(self.archive)
        next(iter(job.states)).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            job.commit(self.pet)
        self.trusted[cp.members("carbon")[0]] = "a" * 64
        with self.assertRaises(ValueError):
            self.update().prepare(self.archive)
        self.assertFalse(cp.active(self.root, self.installed))

    def test_names_and_types(self):
        for name in ("../a", "/a", "c:/x", "A", "v19-poses/0.png", "notices/character.md"):
            with self.subTest(name=name):
                other = self.dir / "bad.zip"
                other.write_bytes(self.archive.read_bytes())
                with ZipFile(other, "a") as z:
                    info = ZipInfo(name)
                    info.external_attr = 0o120777 << 16
                    z.writestr(info, b"x")
                with self.assertRaises(ValueError):
                    self.update().prepare(other)

    def test_bad_manifest(self):
        for text in ('{"format":1,"format":1,"costumes":["carbon"]}',
                     '{"format":true,"costumes":["carbon"]}', '{"format":1,"costumes":["volt"]}'):
            bad = self.dir / "bad.zip"
            with ZipFile(bad, "w") as dst, ZipFile(self.archive) as src:
                for n in src.namelist():
                    dst.writestr(n, text if n == "manifest.json" else src.read(n))
            with self.assertRaises(ValueError):
                self.update().prepare(bad)

    def test_locked_or_failed_publish_restores(self):
        self.update().prepare(self.archive).commit(self.pet)
        prefs = self.pet.preferences
        self.assertTrue(prefs.save(replace(prefs.options, costume="carbon")))
        self.pet.costume = "carbon"
        self.pet.costume_source = ("external",)
        before = (self.root / "active.json").read_bytes()
        def wear(pet, key, match):
            pet.costume = key
            return True
        for target in ("check_unlocked", "Update.publish"):
            with patch("wardrobe.wear", wear), patch("wardrobe_pack." + target, side_effect=OSError):
                with self.assertRaises(OSError):
                    self.update().prepare(remove=["carbon"]).commit(self.pet)
            self.assertEqual((self.root / "active.json").read_bytes(), before)
            self.assertEqual((prefs.options.costume, self.pet.costume), ("carbon", "carbon"))
        # Preference save returning False must also restore worn costume, active.json and preferences.
        with patch("wardrobe.wear", wear), patch.object(prefs, "save", return_value=False):
            with self.assertRaises(ValueError):
                self.update().prepare(remove=["carbon"]).commit(self.pet)
        self.assertEqual((self.root / "active.json").read_bytes(), before)
        self.assertEqual((prefs.options.costume, self.pet.costume), ("carbon", "carbon"))

    def test_zip64_crc_encrypted_overflow_and_unmanaged_preservation(self):
        import struct, subprocess, sys
        # 1) ZIP64 locator and ZIP64 extra field rejected BEFORE ZipFile is ever constructed.
        raw = self.archive.read_bytes()
        # Inject ZIP64 locator signature immediately before 22-byte EOCD.
        fake_z64 = self.dir / "zip64_loc.zip"
        fake_z64.write_bytes(raw[:-22] + b"PK\x06\x07" + b"\x00" * 16 + raw[-22:])
        with patch("wardrobe_pack.zipfile.ZipFile", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.update().prepare(fake_z64)
        # Mismatched EOCD offset/length rejected pre-ZipFile.
        bad_eocd = self.dir / "bad_eocd.zip"
        bad_eocd.write_bytes(raw[:-6] + struct.pack("<IH", 999999, 0))
        with patch("wardrobe_pack.zipfile.ZipFile", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.update().prepare(bad_eocd)
        # 2) Encrypted flag (bit 0) rejected pre-ZipFile.
        enc_zip = self.dir / "enc.zip"
        cd_pos = raw.rfind(b"PK\x01\x02")
        enc_bytes = bytearray(raw)
        enc_bytes[cd_pos + 8] |= 0x01
        enc_zip.write_bytes(bytes(enc_bytes))
        with patch("wardrobe_pack.zipfile.ZipFile", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.update().prepare(enc_zip)
        # 3) CRC mismatch rejected during streaming unpack.
        bad_crc = self.dir / "bad_crc.zip"
        crc_bytes = bytearray(raw)
        crc_bytes[cd_pos + 16] ^= 0xFF
        bad_crc.write_bytes(bytes(crc_bytes))
        with self.assertRaises(ValueError):
            self.update().prepare(bad_crc)
        # 4) Streaming byte-cap overflow (uncompressed stream exceeds cap despite tiny header).
        with patch.object(wp, "LIMIT", 32):
            with self.assertRaises(ValueError):
                self.update().prepare(self.archive)
        # 5) Unmanaged 32-hex dir and extra user file inside retired managed dir are preserved.
        self.update().prepare(self.archive).commit(self.pet)
        old_rev = cp.active(self.root, self.installed)["carbon"]
        extra_user_file = self.root / "versions" / old_rev / "user-keep.txt"
        extra_user_file.write_text("keep-me", encoding="utf8")
        fake_dir = self.root / "versions" / ("f" * 32)
        (fake_dir / "v19-poses").mkdir(parents=True)
        fake_file = fake_dir / "v19-poses" / "1.png"
        fake_file.write_bytes(b"user-owned")
        self.update().prepare(remove=["carbon"]).commit(self.pet)
        self.assertEqual(fake_file.read_bytes(), b"user-owned")
        self.assertEqual(extra_user_file.read_text(encoding="utf8"), "keep-me")
        # 6) Real cross-process exclusive .lock mutex blocks concurrent Update.prepare().
        lock_file = self.root / ".lock"
        holder_code = (
            "import os, sys, time\n"
            "f = open(sys.argv[1], 'a+b')\n"
            "if os.name == 'nt':\n"
            "    import msvcrt; f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)\n"
            "else:\n"
            "    import fcntl; fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "print('LOCKED', flush=True)\n"
            "sys.stdin.readline()\n"
        )
        with subprocess.Popen(
            [sys.executable, "-B", "-c", holder_code, str(lock_file)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as proc:
            try:
                self.assertEqual(proc.stdout.readline().strip(), "LOCKED")
                with self.assertRaises(OSError):
                    self.update().prepare(self.archive)
            finally:
                proc.stdin.write("\n")
                proc.stdin.flush()
                proc.wait(timeout=10)
        self.update().prepare(self.archive).commit(self.pet)
        self.assertIn("carbon", cp.active(self.root, self.installed))

    def test_import_report_rejects_existing_custom_profile_and_aliases(self):
        existing = self.dir / "custom_profile"
        existing.mkdir()
        companion = existing / "companion.json"
        original_bytes = b'{"keep": true}'
        companion.write_bytes(original_bytes)
        args = SimpleNamespace(
            preferences=existing / "unused.ini",
            import_report=existing / "report.json",
            import_wardrobe_pack=self.archive,
            pack=self.installed,
            probe_wardrobe_removal=False,
        )
        with self.assertRaises(ValueError):
            wp.import_report(args, lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Pet created")), Preferences)
        self.assertEqual(companion.read_bytes(), original_bytes)
        # Case-insensitive alias and reserved Windows filename rejected before Pet creation.
        empty_dir = self.dir / "empty_probe"
        empty_dir.mkdir()
        for pref_name, rep_name in (("same.ini", "SAME.INI"), ("CON.ini", "report.json")):
            bad_args = SimpleNamespace(
                preferences=empty_dir / pref_name, import_report=empty_dir / rep_name,
                import_wardrobe_pack=self.archive, pack=self.installed, probe_wardrobe_removal=False,
            )
            with self.assertRaises(ValueError):
                wp.import_report(bad_args, lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Pet created")), Preferences)


class LivePack(PetFixture):
    def setUp(self):
        super().setUp()
        self.dir = d = self.prefs.path.parent
        self.root = cp.user_wardrobe_root(self.prefs)
        self.installed = d / "installed"
        self.enterContext(patch.object(wardrobe, "ROOT", self.installed))
        assets = d / "source"
        folder = assets / "v19-polish/carbon"
        shutil.copytree(d / "pack", folder)
        atlas = QImage(626, 313, QImage.Format_RGBA8888)
        atlas.fill("red")
        (assets / "v19-poses").mkdir()
        self.assertTrue(atlas.save(str(assets / "v19-poses/1.png")))
        self.archive = build(assets, d, "carbon")
        self.pet.wardrobe_assets = {n: digest(assets / n) if (assets / n).exists() else "a" * 64
                                    for n in cp.FILES}

    def job(self):
        return wp.Update(self.root, self.installed, self.pet.wardrobe_assets, self.dir / "pack")

    def test_preview_cancel_cycle_and_same_key_switch(self):
        self.job().prepare(self.archive).commit(self.pet)
        dialog = wardrobe.Wardrobe(self.pet)
        dialog.preview(wardrobe.COSTUMES.index("carbon"))
        self.assertEqual(self.pet.costume, "carbon")
        dialog.reject()
        self.assertEqual(self.pet.costume, "original")
        self.pet.controls.cycle_costume()
        self.assertEqual(self.pet.costume_source[0], "external")
        old = self.pet.buffer
        shutil.copytree(self.dir / "source", self.installed)
        self.assertTrue(wardrobe.wear(self.pet, "carbon", True))
        self.assertEqual(self.pet.costume_source[0], "builtin")
        self.assertIsNot(old, self.pet.buffer)
        self.job().prepare(remove=["carbon"]).commit(self.pet)
        self.assertEqual(self.prefs.options.costume, "carbon")

    def test_missing_backup_refused_then_imported(self):
        path = self.dir / "backup.json"
        profile_backup.export(self.pet.controls, path)
        data = profile_backup.decode(path.read_bytes())["sections"]
        data["preferences"]["costume"] = "carbon"
        preview = profile_backup.Preview(self.pet.controls.settings, profile_backup.encode(data, "2.7.0"))
        with self.assertRaises(profile_backup.RestoreError):
            preview.confirm()
        self.assertEqual(self.prefs.options.costume, "original")
        self.job().prepare(self.archive).commit(self.pet)
        preview.confirm()
        self.assertEqual(self.pet.costume, "carbon")
        with patch("wardrobe_pack.os.replace", side_effect=OSError), self.assertRaises(OSError):
            self.job().prepare(remove=["carbon"]).commit(self.pet)
        self.assertEqual(self.pet.costume, "carbon")
        self.assertEqual(self.prefs.options.costume, "carbon")
        self.job().prepare(remove=["carbon"]).commit(self.pet)
        self.assertEqual(self.pet.costume, "original")

    def test_dialog_close_during_import_and_reopen(self):
        from threading import Event
        entered, release = Event(), Event()
        orig_prepare = wp.Update.prepare

        def slow_prepare(job, archive=None, remove=()):
            entered.set()
            release.wait(5)
            return orig_prepare(job, archive, remove)

        dialog = wardrobe.Wardrobe(self.pet)
        self.addCleanup(dialog.close)
        dialog.show()
        with patch.object(wp.Update, "prepare", slow_prepare):
            dialog.start_update(self.archive)
            self.assertTrue(entered.wait(5))
            dialog.reject()
            self.assertTrue(dialog.pending_close)
            self.assertTrue(dialog.job.cancel.is_set())
            release.set()
            while dialog.job is not None:
                self.app.processEvents()
        self.assertFalse(cp.active(self.root, self.installed))
        # Reopening dialog and importing cleanly succeeds with no stale state.
        reopened = wardrobe.Wardrobe(self.pet)
        self.addCleanup(reopened.close)
        reopened.show()
        reopened.start_update(self.archive)
        while reopened.job is not None:
            self.app.processEvents()
        self.assertIn("carbon", cp.active(self.root, self.installed))
        self.assertTrue(reopened.group.button(wardrobe.COSTUMES.index("carbon")).isEnabled())

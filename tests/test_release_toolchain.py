import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import build_release as build


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="path with spaces ")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(build, "root", root))
        self.local = root / "out/toolchain/inno-6.7.3/ISCC.exe"
        self.local.parent.mkdir(parents=True)
        self.external = root / "external/ISCC.exe"
        self.external.parent.mkdir()
        self.enterContext(patch.dict(os.environ, PATH=os.pathsep.join(
            ["", ".", str(Path.cwd()), str(self.external.parent)])))

    def test_split_default_and_full_preserve_existing_outputs(self):
        out = self.local.parent / "candidate"
        out.mkdir()
        marker = out / "keep"
        marker.write_bytes(b"old")
        for mode in ([], ["--mode", "full"]):
            args = ["build_release", "--release", "2.7.0", "--out-dir", str(out), *mode]
            with patch.object(sys, "argv", args), patch.object(build, "resolve_iscc"), \
                 patch.object(build, "verify_iscc"), patch.object(os, "chdir"), \
                 patch.object(sys, "path", sys.path.copy()), patch.object(subprocess, "run") as run, \
                 patch.object(sys, "stderr"), self.assertRaises(SystemExit):
                build.main()
            run.assert_not_called()
            self.assertEqual(marker.read_bytes(), b"old")

    def test_priority_and_spaces(self):
        self.external.touch()
        self.assertEqual(build.resolve_iscc(), self.external)
        self.local.touch()
        self.assertEqual(build.resolve_iscc(), self.local)
        self.assertEqual(build.resolve_iscc(self.external), self.external)
        with self.assertRaises(FileNotFoundError):
            build.resolve_iscc(self.external.with_suffix(".missing"))

    def test_no_implicit_cwd(self):
        with patch.object(Path, "cwd", return_value=self.external.parent):
            self.external.touch()
            with self.assertRaises(FileNotFoundError):
                build.resolve_iscc()

    @unittest.skipUnless(sys.platform == "win32", "Authenticode")
    def test_status_and_publisher(self):
        with patch.object(subprocess, "run") as run:
            for status, signer in [("Valid", "other"), ("UnknownError", build.PUBLISHER)]:
                run.return_value.stdout = f"{status}\n{signer}\n"
                with self.assertRaises(RuntimeError):
                    build.verify_iscc(self.external)
            run.return_value.stdout = f"Valid\n{build.PUBLISHER}\n"
            build.verify_iscc(self.external)
            self.assertEqual(run.call_args.kwargs["env"]["PET_ISCC"], str(self.external))

    def test_signature_error_aborts_before_build(self):
        self.local.touch()
        self.external.touch()
        with patch.object(sys, "argv", ["build_release"]), \
             patch.object(build, "verify_iscc", side_effect=OSError) as verify, \
             patch.object(subprocess, "run") as run:
            with self.assertRaises(OSError):
                build.main()
            verify.assert_called_once_with(self.local)
            run.assert_not_called()

    def test_import_is_inert(self):
        subprocess.run([sys.executable, "-c",
                        "import os,sys,subprocess,pathlib; cwd=os.getcwd(); "
                        "subprocess.run=pathlib.Path.mkdir=None; "
                        "before=sys.path.copy(); import tools.build_release; "
                        "assert os.getcwd()==cwd and before==sys.path", "--invalid"],
                       cwd=Path(__file__).resolve().parents[1], check=True)

    @unittest.skipUnless(sys.platform == "win32", "Windows file sharing lock")
    def test_lock_readonly_blocks_write_and_delete(self):
        self.local.write_bytes(b"iscc-bytes")
        with build.lock_readonly(self.local):
            self.assertEqual(self.local.read_bytes(), b"iscc-bytes")
            with self.assertRaises(PermissionError):
                self.local.write_bytes(b"tampered")
            with self.assertRaises(PermissionError):
                self.local.unlink()

    def test_mid_build_replacement_aborts_before_launching_iscc(self):
        self.local.write_bytes(b"original-iscc")
        calls = []

        def fake_verify(path):
            calls.append(Path(path).read_bytes())
            if Path(path).read_bytes() != b"original-iscc":
                raise RuntimeError("Untrusted ISCC signature or publisher")

        # Initial pre-build check passes, then file is swapped before invocation.
        with patch.object(build, "verify_iscc", side_effect=fake_verify):
            build.verify_iscc(self.local)
            self.local.write_bytes(b"swapped-iscc")
            launched = []
            with self.assertRaisesRegex(RuntimeError, "Untrusted ISCC"):
                build.run_verified_iscc(self.local, "/Q", runner=lambda cmd, **kw: launched.append(cmd))
            self.assertEqual(calls, [b"original-iscc", b"swapped-iscc"])
            self.assertEqual(launched, [])

        # When untampered, re-verification holds the lock and launches the same path.
        self.local.write_bytes(b"original-iscc")
        launched = []
        with patch.object(build, "verify_iscc", side_effect=fake_verify):
            build.run_verified_iscc(self.local, "/Q", runner=lambda cmd, **kw: launched.append(cmd))
        self.assertEqual(launched, [(self.local, "/Q")])

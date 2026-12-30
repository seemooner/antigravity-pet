from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import login_start


class StartupTests(unittest.TestCase):
    def setUp(self):
        registry = patch.object(login_start, "winreg")
        self.registry = registry.start()
        self.registry.OpenKey.side_effect = FileNotFoundError
        self.addCleanup(registry.stop)

    def test_setup_registration_and_alternate_uninstaller_number(self):
        with TemporaryDirectory() as tmp:
            exe = Path(tmp).resolve() / "Antigravity Pet" / "AntigravityPet.exe"
            exe.parent.mkdir()
            exe.touch()
            uninstaller = exe.with_name("unins007.exe")
            uninstaller.touch()
            self.assertFalse(login_start.is_setup_install(exe))
            self.registry.OpenKey.side_effect = None
            values = {"InstallLocation": str(exe.parent), "UninstallString": f'"{uninstaller}"'}
            self.registry.QueryValueEx.side_effect = lambda _, name: (values[name], 1)
            self.assertTrue(login_start.is_setup_install(exe))
            for name, replacement in (
                ("InstallLocation", str(exe.parent.parent)),
                ("UninstallString", f'"{exe.with_name("unins008.exe")}"'),
                ("UninstallString", f'"{uninstaller}" /SILENT'),
                ("UninstallString", f'"{exe.parent.parent / uninstaller.name}"'),
            ):
                with self.subTest(name=name, replacement=replacement):
                    original = values[name]
                    values[name] = replacement
                    self.assertFalse(login_start.is_setup_install(exe))
                    values[name] = original

    def test_source_never_registers(self):
        self.assertIsNone(login_start.managed_executable())
        with self.assertRaises(OSError):
            login_start.configure(None, True)

    def test_stale_version_not_allowed(self):
        with patch.object(login_start,"managed_executable",return_value=Path("other")), \
             patch.object(login_start.subprocess,"run") as run:
            with self.assertRaises(OSError):
                login_start.configure(Path("old"), False)
            run.assert_not_called()

    @unittest.skipUnless(login_start.sys.platform=="win32","Windows login integration")
    def test_only_active_managed_executable(self):
        with TemporaryDirectory() as tmp:
            exe=Path(tmp)/"AntigravityPet/versions/0.7.2-local/AntigravityPet.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            with patch.object(login_start.sys,"frozen",True,create=True), \
                 patch.object(login_start.sys,"executable",str(exe)), \
                 patch.object(login_start,"QStandardPaths") as paths, \
                 patch.object(login_start,"points_to",return_value=True) as points:
                paths.writableLocation.return_value=tmp
                self.assertIsNone(login_start.managed_executable())
                (exe.parent/".pet-files.json").touch()
                self.assertEqual(login_start.managed_executable(),exe)
                points.return_value=False
                self.assertIsNone(login_start.managed_executable())

    @unittest.skipUnless(login_start.sys.platform=="win32","Windows login integration")
    def test_verify_write_and_use_expected_version(self):
        exe=Path("C:/Fixture With Spaces/0.7.2-local/AntigravityPet.exe")
        with patch.object(login_start,"managed_executable",return_value=exe), \
             patch.object(login_start.subprocess,"run") as run, \
             patch.object(login_start,"enabled",return_value=True):
            login_start.configure(exe,True)
            self.assertEqual(run.call_args.args[0][-3:],["EnableStartup","-ExpectedVersion","0.7.2-local"])
            with self.assertRaises(OSError):
                login_start.configure(exe,False)

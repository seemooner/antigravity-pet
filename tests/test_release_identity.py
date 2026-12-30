from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import sys
import login_start
from diagnostics import TITLE, VERSION

class ReleaseTests(TestCase):
    def test_brand(self):
        self.assertEqual(TITLE, "Antigravity Pet " + VERSION)
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertTrue(Path("branding/antigravity.ico").is_file())

    @mock.patch.object(login_start.sys, "frozen", True, create=True)
    def test_installed_login_shortcut(self):
        if sys.platform != "win32":
            self.skipTest("Windows shell links")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            exe = root/"Programs/AntigravityPet/AntigravityPet.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            uninstaller = exe.with_name("unins003.exe")
            uninstaller.touch()
            link = root/"Antigravity Pet.lnk"
            with mock.patch.object(login_start.sys, "executable", str(exe)), \
                 mock.patch.object(login_start, "winreg") as registry, \
                 mock.patch.object(login_start, "startup_link", return_value=link):
                values = {"InstallLocation": str(exe.parent), "UninstallString": f'"{uninstaller}"'}
                registry.QueryValueEx.side_effect = lambda _, name: (values[name], 1)
                self.assertEqual(login_start.managed_executable(), exe)
                login_start.configure(exe, True)
                self.assertTrue(login_start.enabled(exe))
                login_start.configure(exe, False)
                self.assertFalse(link.exists())

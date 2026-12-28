"""Managed per-user login shortcut. Portable copies never change startup."""
from pathlib import Path
import os
import subprocess
import sys

from PySide6.QtCore import QFileInfo, QStandardPaths


def managed_executable():
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    if is_setup_install(exe):
        return exe
    root = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))/"AntigravityPet"/"versions"
    if exe.parent.parent != root.resolve() or not (exe.parent/".pet-files.json").is_file():
        return None
    return exe if points_to(root/"AntigravityPet.lnk", exe) else None


def points_to(link, exe):
    target = QFileInfo(str(link)).symLinkTarget()
    return bool(target) and Path(target).resolve() == exe.resolve()


def is_setup_install(exe):
    local = os.environ.get("LOCALAPPDATA")
    return bool(local and exe == (Path(local)/"Programs/AntigravityPet/AntigravityPet.exe").resolve()
                and (exe.parent/"unins000.exe").is_file())


def startup_link(exe):
    import ctypes
    folder = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 7, None, 0, folder):
        raise OSError("Startup folder unavailable")
    return Path(folder.value)/("Antigravity Pet.lnk" if is_setup_install(exe) else "AntigravityPet.lnk")


def enabled(exe):
    link = startup_link(exe)
    return points_to(link, exe)


def configure(exe, wanted):
    if exe != managed_executable() or exe is None:
        raise OSError("Not the active installation")
    if is_setup_install(exe):
        from PySide6.QtCore import QFile
        link = startup_link(exe)
        if wanted and not os.path.lexists(link):
            if not QFile.link(str(exe), str(link)):
                raise OSError("Cannot create startup shortcut")
        elif not wanted and points_to(link, exe):
            link.unlink()
        if enabled(exe) != wanted:
            raise OSError("Startup shortcut verification failed")
        return
    shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-File",
                    str(exe.parent/"Manage.ps1"), "-Action", "EnableStartup" if wanted else "DisableStartup",
                    "-ExpectedVersion", exe.parent.name], timeout=15, check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    if enabled(exe) != wanted:
        raise OSError("Startup shortcut verification failed")

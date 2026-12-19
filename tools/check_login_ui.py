"""Route only the OS paths to a dedicated test installation, never the user's Startup."""
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
from PySide6.QtWidgets import QApplication

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import diagnostics
import login_start
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet

root=Path(sys.argv[1]).resolve()
assert root.is_relative_to(Path("out").resolve())
version=sys.argv[2] if len(sys.argv)>2 else diagnostics.VERSION
exe=root/version/"AntigravityPet.exe"
assert login_start.points_to(root/"AntigravityPet.lnk",exe)
link=root/"TestStartup.lnk"
assert not link.exists()
run=subprocess.run


def isolated(command,**kwargs):
    assert Path(command[4])==exe.parent/"Manage.ps1"
    return run([*command,"-InstallRoot",str(root)],**kwargs)


app=QApplication([])
app.setQuitOnLastWindowClosed(False)
pet=Pet(MotionPack(exe.parent/"assets"),preferences=Preferences(root/"ui-test.ini"))
try:
    pet.show()
    dialog=pet.controls.settings
    dialog.open_current()
    assert not dialog.autostart.isEnabled()
    dialog.reject()
    with patch.object(login_start,"managed_executable",return_value=exe), \
         patch.object(login_start,"enabled",side_effect=lambda path:login_start.points_to(link,path)), \
         patch.object(subprocess,"run",side_effect=isolated):
        dialog.open_current()
        assert dialog.autostart.isEnabled() and not dialog.autostart.isChecked()
        dialog.autostart.setChecked(True)
        dialog.reject()
        assert not link.exists()
        for desired in (True,False):
            dialog.open_current()
            assert dialog.autostart.isChecked()!=desired
            dialog.autostart.setChecked(desired)
            dialog.commit()
            assert not dialog.isVisible(),dialog.error.text()
            assert login_start.points_to(link,exe)==desired
        assert not link.exists()
    print("PASS: portable disabled, cancel, enable, reopen, disable with isolated Windows shortcuts")
finally:
    pet.close()

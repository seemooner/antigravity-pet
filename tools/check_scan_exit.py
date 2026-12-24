"""Force shutdown while an audit is blocked, then release it after Qt teardown."""
import sys
from pathlib import Path
from threading import Event
from unittest.mock import patch
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from shiboken6 import delete
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences
from star_controller import StarController

app=QApplication([])
app.setQuitOnLastWindowClosed(False)
errors=[]
def report(typ,err,tb):
    errors.append(str(err))
    sys.__excepthook__(typ,err,tb)
sys.excepthook=report
with TemporaryDirectory() as tmp:
    pack=MotionPack(sys.argv[1])
    for i in range(int(sys.argv[2])):
        entered,release=Event(),Event()
        def blocked(*args,**kwargs):
            entered.set()
            release.wait(5)
            return None
        with patch("token_panel.audit",blocked):
            pet=Pet(pack,preferences=Preferences(Path(tmp)/"settings.ini"))
            pet.controls.fullscreen_timer.stop()
            pet.stars=StarController(pet)
            pet.show()
            pet.stars.scan()
            assert entered.wait(3)
            pet.close()
            delete(pet)
            release.set()
            assert QThreadPool.globalInstance().waitForDone(3000)
            app.processEvents()
            assert not errors,errors
print("PASS shutdown",sys.argv[2])

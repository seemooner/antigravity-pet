from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from PySide6.QtCore import QTimer, QEventLoop
from PySide6.QtWidgets import QApplication,QMenu
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
from pet_v01 import Pet
from pet_preferences import Preferences
from motion import MotionPack


def wait(ms):
    loop=QEventLoop()
    QTimer.singleShot(ms,loop.quit)
    loop.exec()


def ready():
    start=time.monotonic()
    while not dialog.refresh.isEnabled() and time.monotonic()-start<60:
        wait(50)
    assert dialog.refresh.isEnabled()
    wait(150)


app=QApplication([])
app.setQuitOnLastWindowClosed(False)
out=Path(sys.argv[2])
out.mkdir(exist_ok=True,parents=True)
pet=Pet(MotionPack(sys.argv[1]),preferences=Preferences(out/'prefs.ini'))
fixture_tmp = TemporaryDirectory()
try:
    from token_panel import TokenDialog
    from test_token_cache import fixture
    pet.controls.tokens = TokenDialog(pet)
    source = Path(fixture_tmp.name).resolve()
    fixture(source / "one.db", seconds=int(time.time()))
    pet.controls.tokens.folder = source
    pet.show()
    menu=QMenu()
    pet.populate_menu(menu)
    stats = next(a for a in menu.actions() if a.text()=="额度与统计").menu()
    next(a for a in stats.actions() if a.text()=="Token 统计").trigger()
    dialog=pet.controls.tokens
    ready()
    assert dialog.data and dialog.table.rowCount()==7,dialog.status.text()
    assert pet.changed>1
    dialog.grab().save(str(out/'dark.png'))
    data=dialog.data
    for i,key in enumerate(('input','output','cache_read','cache_write')):
        dialog.metric_box.setCurrentIndex(i)
        for j in (0,1,2,3):
            dialog.span.setCurrentIndex(j)
            if j==3:
                assert sum(v for _,v in dialog.trend.values)+data['undated'].get(key,0)==data[key]
    dialog.metric_box.setCurrentIndex(2)
    dialog.span.setCurrentIndex(2)
    dialog.hide()
    pet.preferences.options=replace(pet.preferences.options,theme='light')
    (source / "broken.db").write_bytes(b"invalid")
    pet.controls.refresh_menu()
    stats = next(a for a in pet.controls.menu.actions() if a.text()=="额度与统计").menu()
    next(a for a in stats.actions() if a.text()=="Token 统计").trigger()
    ready()
    assert dialog.data is data and "保留" in dialog.status.text()
    dialog.grab().save(str(out/'light.png'))
    print(app.platformName(),data['unique'],len(data['daily']),"days; menu, tray, totals and recovery passed")
finally:
    pet.close()
    fixture_tmp.cleanup()

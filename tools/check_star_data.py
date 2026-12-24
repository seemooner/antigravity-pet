"""Exercise the production quota presenter using deterministic offline data."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from dataclasses import replace
import sys
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences
from star_controller import StarController
from quota_contract import Bucket
from quota_history import QuotaSnapshot

app=QApplication([])
with TemporaryDirectory() as tmp:
    prefs=Preferences(Path(tmp)/"prefs.ini")
    prefs.save(replace(prefs.options,refresh_minutes=0))
    assert prefs.options.refresh_minutes==0
    p=Pet(MotionPack(sys.argv[1]),preferences=prefs,live_quota=True,history_path=Path(tmp)/"history.json")
    p.controls.fullscreen_timer.stop()
    p.stars=s=StarController(p,True)
    p.move(10,10)
    p.show()
    QTest.qWait(50)
    s.open(1)
    client=p.quota_client
    now=datetime.now(timezone.utc)
    buckets=(Bucket("5h",.64,now+timedelta(hours=2)),Bucket("weekly",.82,now+timedelta(days=4)))
    client.state.groups={"Gemini":buckets}
    client.state.updated_at=now
    client.state.status="fresh"
    client.history=(QuotaSnapshot(now,client.state.groups),)
    client.changed.emit()
    assert s.fraction() in (.64,.82)
    assert s.series(s.quota.history_view)
    s.windows[1].grab()
    client.state.status="offline"
    client.changed.emit()
    assert s.fraction() in (.64,.82)
    old=s.token.data
    s.token.loaded(dict(old,failed=1,daily={}))
    assert s.token.data==old
    print("PASS",s.quota.freshness_badge.text(),s.token.status.text())
    p.close()

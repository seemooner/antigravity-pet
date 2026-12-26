"""Developer-only native frame sweep. Real-time measurements use playback_check."""
import json
import time
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from wardrobe import Wardrobe, COSTUMES, pose
from costume_motion import RIGGED
from diagnostics import VERSION
from playback_check import wait


def run(pet, path):
    app = QApplication.instance()
    app.setQuitOnLastWindowClosed(False)
    pet.controls.fullscreen_timer.stop()
    pet.ambient_enabled = False
    pet.setAttribute(Qt.WA_ShowWithoutActivating)
    pet.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    pet.set_pet_size(320)
    pet.show()
    wait(300)
    dialog = Wardrobe(pet)
    rows = []
    try:
        for i, key in enumerate(COSTUMES):
            screen = app.screens()[i % len(app.screens())]
            pet.move(screen.availableGeometry().center()-pet.rect().center())
            dialog.group.button(i).click()
            wait(300)
            if pet.costume != key or pet.screen() != screen:
                raise RuntimeError(f"Failed to load {key}")
            pet.timer.stop()
            pet.mix = 1.
            pet.entry = pet.source_frame = pet.composite = None
            sheet = QImage(6*160, 4*180, QImage.Format_ARGB32)
            sheet.fill("#211c30")
            for j, (name, track) in enumerate(pet.pack.tracks.items()):
                pet.action = name
                times = []
                for k, (_, _, x, y, w, h, _) in enumerate(track.frames):
                    start = time.perf_counter_ns()
                    if key != "original" and name in RIGGED:
                        image, _ = pose(pet, name, k, None, life=pet.life)
                        raw = None
                    else:
                        raw = pet.pack.decode(name,k)
                        image = QImage(raw,w,h,w*4,QImage.Format_RGBA8888_Premultiplied)
                    if image.isNull():
                        raise RuntimeError((key,name,k))
                    pet.frame = (name,k,image,raw,(x,y,w,h))
                    pet.repaint()
                    if pet.presented is not pet.frame:
                        raise RuntimeError(("paint",key,name,k))
                    times.append((time.perf_counter_ns()-start)/1e6)
                    if k == len(track.frames)//2:
                        snap = pet.grab()
                        p = QPainter(sheet)
                        p.setRenderHint(QPainter.SmoothPixmapTransform)
                        p.translate((j%6)*160,(j//6)*180)
                        p.drawPixmap(0,0,160,160,snap)
                        p.setPen(Qt.white)
                        p.drawText(0,158,160,22,Qt.AlignCenter,name)
                        p.end()
                    if k % 8 == 0:
                        app.processEvents()
                        pet.timer.stop()
                rows.append(dict(costume=key, action=name, frames=len(times),
                                 dpr=pet.devicePixelRatioF(), p95_work_ms=sorted(times)[int(.95*len(times))],
                                 over_budget=sum(v > frame[-1] for v,frame in zip(times,track.frames))))
            if not sheet.save(str(path.parent/f"{key}-actions.png")):
                raise OSError("contact sheet")
            path.write_text(json.dumps(dict(version=VERSION,backend=app.platformName(),rows=rows),indent=2),"utf8")
            pet.action = "idle"
            pet.frame = pet.presented = None
        return 0
    finally:
        pet.close()

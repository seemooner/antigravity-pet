"""Validate the actual two eye masks at both desktop sizes, without moving the cursor."""
from pathlib import Path
import sys
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_v01 import Pet
from pupil_follow import centres


def render(pet, folder, size):
    pet.set_pet_size(size)
    sheet = QImage(720, 360, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(0xff40394f)
    s = size/320
    for row, name in enumerate(("idle", "gaze_left", "gaze_right")):
        track = pet.pack.tracks[name]
        n = track.frame_at(track.ends[-1]*(0 if not row else .43))
        _, _, x, y, w, h, _ = track.frames[n]
        pixels = pet.pack.decode(name, n)
        image = QImage(pixels, w, h, w*4, QImage.Format_RGBA8888_Premultiplied)
        pet.frame = name, n, image, pixels, (x, y, w, h)
        pet.action = name
        pet.mix = 1.
        eyes = centres(name, (track.ends[n-1] if n else 0)/track.ends[-1])
        for col, point in enumerate((None, (180, -200), (180, 400))):
            pet.pupils.clear()
            for t in range(0, 320, 16):
                pet.pupils.advance(t, eyes, point)
            actual = pet.grab().toImage()
            if point is None:
                base = actual
            else:
                for cx,cy in eyes:
                    assert any(base.pixel(i,j) != actual.pixel(i,j)
                               for i in range(round(cx*s)-3, round(cx*s)+4)
                               for j in range(round(cy*s)-3, round(cy*s)+4))
                assert base.copy(0, size//2, size, size//2) == actual.copy(0, size//2, size, size//2)
            painter = QPainter(sheet)
            painter.drawImage(QRectF(240*col,120*row,240,120), actual, QRectF(140*s,75*s,80*s,40*s))
            painter.end()
    assert sheet.save(str(folder / f"pupils-{size}.png"))


if __name__ == "__main__":
    app = QApplication([])
    folder = Path(sys.argv[2])
    folder.mkdir(exist_ok=True, parents=True)
    pet = Pet(MotionPack(sys.argv[1]))
    try:
        for size in (256, 320):
            render(pet, folder, size)
    finally:
        pet.close()
    print("PASS both irises, idle and turns, 256/320")

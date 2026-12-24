"""Review the actual Qt painter on selected poses without system input."""
from pathlib import Path
import sys

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack


def render(pet, folder, size):
    pet.set_pet_size(size)
    sheet = QImage(size*4, size*2, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(0xff40394f)
    poses = (("calm", "idle"), ("happy", "happy"), ("fond", "pat"), ("shy", "shy"),
             ("curious", "gaze_left"), ("focused", "quota"), ("surprised", "lift"), ("sleepy", "yawn"))
    for i, (mood, name) in enumerate(poses):
        track = pet.pack.tracks[name]
        n = track.frame_at(track.ends[-1] * .46)
        _, _, x, y, w, h, _ = track.frames[n]
        pixels = pet.pack.decode(name, n)
        image = QImage(pixels, w, h, w*4, QImage.Format_RGBA8888_Premultiplied)
        pet.frame = name, n, image, pixels, (x, y, w, h)
        pet.action = name
        pet.mood.current = mood
        pet.mood.until = pet.now_ms() + 5000
        pet.mood.changed = pet.now_ms() - 650
        actual = pet.grab().toImage()
        pet.mood.changed -= 2000
        assert (actual != pet.grab().toImage()) == (mood != "calm")
        painter = QPainter(sheet)
        painter.drawImage(i%4*size, i//4*size, actual)
        painter.end()
    assert sheet.save(str(folder / f"moods-{size}.png"))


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
    print("PASS: 8 mood previews at 256 and 320")

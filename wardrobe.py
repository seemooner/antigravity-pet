"""Live wardrobe for the five approved costumes."""
from dataclasses import replace
from math import exp, tanh
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QRectF
from PySide6.QtGui import QImage, QPainter, QPixmap, QIcon
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QVBoxLayout, QPushButton,
                              QToolButton, QCheckBox, QLabel, QButtonGroup)
from motion import MotionPack, FrameBuffer
from pet_preferences import COSTUMES
from star_card_style import PALETTES

from costume_paths import ROOT
STYLES = dict(rainbow=0, carbon=1, volt=2, soda=3)
LABELS = ("虹彩气球", "黑钻 Carbon", "紫电工坊", "星穹礼服", "晴空汽水")
ACCENTS = dict(rainbow=("#ffb1c6", "#a33561"), carbon=("#dfb8fa", "#733f8c"),
               volt=("#b7b5ff", "#5246b3"), soda=("#83dbff", "#116795"))


def costume_pack(folder, base):
    import json
    from motion import Track
    from costume_motion import RIGGED
    pack = MotionPack(folder)
    live = json.loads((folder/"index.json").read_text("utf8")).get("live_tracks", [])
    if live:
        if set(live) != RIGGED or set(live) & pack.tracks.keys() or pack.size != 320:
            raise ValueError("Unsupported live pose set")
        for name in live:
            timing = base.tracks[name]
            frames = tuple((0, 0, 0, 0, 320, 320, row[-1]) for row in timing.frames)
            pack.tracks[name] = Track(frames, timing.ends, 1., (0., 0.))
        pack.tracks = {name: pack.tracks[name] for name in base.tracks}
    return pack


def wear(pet, key, match):
    if pet.costume != key:
        pack = pet.base_pack
        if key != "original":
            try:
                atlas = ROOT / "v19-poses" / f"{STYLES[key]}.png"
                if QImage(str(atlas)).isNull():
                    return False
                pack = costume_pack(ROOT / "v19-polish" / key, pet.base_pack)
                if any(pack.tracks[k].ends != t.ends for k, t in pet.base_pack.tracks.items()):
                    return False
                pack.decode("quota", 0)
                from tools.rig_v19_r5 import layers
                layers(STYLES[key])
            except (OSError, KeyError, ValueError, IndexError):
                return False
        pet.buffer.close()
        pet.pack = pack
        pet.buffer = FrameBuffer(pack)
        pet.buffer.select(pet.action)
        pet.frame = pet.presented = pet.composite = None
        pet.entry = pet.source_frame = pet.source_surface = None
        pet.mix = 1.
        if pet.isVisible() and not pet.dock:
            pet.costume_start = pet.now_ms()
        pet.switching_costume = True
        pet.costume = key
        if key == "original" and getattr(pet, "interrupt_track", None):
            pet.interrupt_track = None
            if hasattr(pet, "life"):
                pet.life.clear_interrupt()
        pet.pose_key = pet.pose_image = None
        pet.look = getattr(pet, "look", (0., 0.))
        pet.look_time = pet.now_ms()
        if pet.isVisible() and not pet.dock:
            # Resolve the current beat immediately, before a queued repaint can expose a blank.
            pet.update_frame()
        else:
            pet.wake()
    pet.costume_accent = ACCENTS.get(key) if match else None
    if hasattr(pet, "stars"):
        for surface in pet.stars.windows.values():
            surface.update()
    return True


def pose(pet, action, index, point, *, phase=None, life=None):
    from costume_motion import draw
    if life is not None:
        count = len(pet.pack.tracks[action].frames)
        t = min(1., max(0., float(phase))) if phase is not None else index / max(1, count - 1)
        gaze = None if action == "tail_glance" else life.gaze
        key = (pet.costume, action, round(t, 4), round(life.clock, 4), life.interrupted)
        if key == pet.pose_key:
            return pet.pose_image, False
        pet.pose_image = draw(None, 1, action, t, STYLES[pet.costume], gaze, life)
        pet.pose_key = key
        return pet.pose_image, True
    now = pet.now_ms()
    weight = 1 - exp(-max(0, now-pet.look_time)/95)
    pet.look_time = now
    target = (0., 0.) if point is None else (tanh((point[0]-160)/192), tanh((point[1]-118)/192))
    pet.look = tuple(v + (t-v)*weight for v, t in zip(pet.look, target))
    gaze = tuple(round(v, 3) for v in pet.look) if action in ("idle", "blink") else None
    key = (action, index, gaze)
    if key == pet.pose_key:
        return pet.pose_image, False
    count = len(pet.pack.tracks[action].frames)
    pet.pose_image = draw(None, 1, action, index/max(1, count-1), STYLES[pet.costume], gaze)
    pet.pose_key = key
    return pet.pose_image, True


def thumbnail(pet, key):
    if key != "original":
        from costume_motion import draw
        return draw(None, 1, "idle", .2, STYLES[key])
    pack = pet.base_pack
    track = pack.tracks["idle"]
    _, _, x, y, w, h, _ = track.frames[0]
    raw = pack.decode("idle", 0)
    image = QImage(320, 320, QImage.Format_RGBA8888_Premultiplied)
    image.fill(0)
    p = QPainter(image)
    s = 320 * track.scale / pack.size
    p.drawImage(QRectF(x*s+160*(1-track.scale)+320*track.offset[0],
                       y*s+320*(1-track.scale)+320*track.offset[1], w*s, h*s),
                QImage(raw, w, h, w*4, image.format()))
    p.end()
    return image


class Wardrobe(QDialog):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.setWindowTitle("星穹衣橱")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, pet.preferences.options.always_on_top)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        self.heading = QLabel()
        layout.addWidget(self.heading)
        cards = QHBoxLayout()
        cards.setSpacing(8)
        layout.addLayout(cards)
        self.group = QButtonGroup(self)
        for i, key in enumerate(COSTUMES):
            b = QToolButton()
            b.setText(LABELS[i])
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(128, 128))
            if key == "original" or (ROOT/"v19-poses"/f"{STYLES[key]}.png").is_file():
                b.setIcon(QIcon(QPixmap.fromImage(thumbnail(pet, key))))
            else:
                b.setEnabled(False)
            self.group.addButton(b, i)
            cards.addWidget(b)
        self.match = QCheckBox("额度星盘与 Token 面板跟随服装配色")
        self.match.setChecked(pet.preferences.options.match_colors)
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(self.match)
        row.addStretch()
        cancel = QPushButton("取消")
        apply = QPushButton("应用造型")
        apply.setObjectName("apply")
        apply.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(apply)
        cancel.clicked.connect(self.reject)
        apply.clicked.connect(self.commit)
        self.group.idClicked.connect(self.preview)
        self.match.toggled.connect(lambda: self.preview(self.group.checkedId()))
        self.preview(COSTUMES.index(pet.costume))

    def preview(self, i):
        key = COSTUMES[i]
        if not wear(self.pet, key, self.match.isChecked()):
            self.group.button(COSTUMES.index(self.pet.costume)).setChecked(True)
            self.heading.setText("服装资源不完整，已保留当前造型")
            return
        self.group.button(i).setChecked(True)
        self.group.button(i).setFocus()
        self.heading.setText(f"<b style='font-size:20px'>星穹衣橱</b>　{LABELS[i]} · 试穿中")
        theme = self.pet.preferences.options.theme
        bg, soft, border, ink, muted, accent, _, _ = PALETTES[theme]
        if key in ACCENTS:
            accent = ACCENTS[key][theme == "light"]
        self.setStyleSheet(f"""
            QDialog {{background:{bg}}}
            QWidget {{color:{ink}; font:14px "Microsoft YaHei UI"}}
            QToolButton, QPushButton {{background:{soft};border:2px solid {soft};border-radius:14px;padding:7px 3px}}
            QToolButton:hover, QPushButton:hover {{border-color:{muted}}}
            QToolButton:focus {{border-color:{muted};border-style:dotted}}
            QToolButton:checked {{border:2px solid {accent};color:{accent}}}
            QPushButton {{padding:7px 17px}}
            QPushButton#apply {{background:{accent};color:{bg};font-weight:bold;border-color:{accent}}}
            QPushButton:focus {{border-color:{ink}}}
        """)

    def commit(self):
        prefs = self.pet.preferences
        if prefs.save(replace(prefs.options, costume=self.pet.costume, match_colors=self.match.isChecked())):
            self.accept()
        else:
            self.heading.setText("保存失败，请重试或取消试穿")

    def reject(self):
        options = self.pet.preferences.options
        wear(self.pet, options.costume, options.match_colors)
        super().reject()

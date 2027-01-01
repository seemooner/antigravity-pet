"""Live wardrobe for the five approved costumes."""
from dataclasses import replace
from functools import lru_cache
import json
from math import exp, tanh
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QRectF, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap, QIcon
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QVBoxLayout, QPushButton,
                              QToolButton, QSizePolicy, QLabel, QButtonGroup, QMessageBox, QFileDialog)
from diagnostics import FROZEN, MANIFEST, digest
from motion import MotionPack, FrameBuffer
from pet_preferences import COSTUMES
from star_card_style import PALETTES, StyledCheckBox

from costume_paths import ROOT
import costume_paths as paths
STYLES = paths.STYLES
LABELS = ("虹彩气球", "黑钻 Carbon", "紫电工坊", "星穹礼服", "晴空汽水")
ACCENTS = dict(rainbow=("#ffb1c6", "#a33561"), carbon=("#dfb8fa", "#733f8c"),
               volt=("#b7b5ff", "#5246b3"), soda=("#83dbff", "#116795"))


def costume_pack(folder, base, *, stream=None):
    from motion import Track
    from costume_motion import RIGGED
    pack = MotionPack(folder, stream=stream)
    live = pack.live_tracks
    if live:
        if set(live) != RIGGED or set(live) & pack.tracks.keys() or pack.size != 320:
            raise ValueError("Unsupported live pose set")
        for name in live:
            timing = base.tracks[name]
            frames = tuple((0, 0, 0, 0, 320, 320, row[-1]) for row in timing.frames)
            pack.tracks[name] = Track(frames, timing.ends, 1., (0., 0.))
        pack.tracks = {name: pack.tracks[name] for name in base.tracks}
    return pack


RESOURCE_ERRORS = (OSError, KeyError, ValueError, IndexError, TypeError, OverflowError, RecursionError, AttributeError)


def visible_image(image):
    if image.isNull():
        return False
    alpha = image.convertToFormat(QImage.Format_Alpha8)
    pixels = alpha.constBits()
    stride, width = alpha.bytesPerLine(), alpha.width()
    return any(any(pixels[start:start + width]) for start in range(0, len(pixels), stride))


@lru_cache(maxsize=32)
def asset_digest(path, _file_state):
    return digest(path)


def file_state(path):
    stat = paths.local(path.absolute())
    return path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def verify_costume_files(atlas, folder):
    if not FROZEN:
        return
    manifest = json.loads(MANIFEST.read_text("utf8"))
    if not isinstance(manifest, dict):
        raise ValueError("Invalid build manifest")
    expected = manifest.get("assets")
    require_all = manifest.get("asset_layout") == "wardrobe-v1"
    if expected is None:
        if require_all or "assets" in manifest:
            raise ValueError("Invalid build manifest assets")
        expected = {}
    elif not isinstance(expected, dict):
        raise ValueError("Invalid build manifest assets")
    for path in (atlas, folder / "index.json", folder / "frames.bin"):
        recorded = expected.get(path.relative_to(ROOT).as_posix())
        if recorded is None:
            if require_all:
                raise ValueError("Missing costume resource hash")
            continue
        if not isinstance(recorded, str):
            raise ValueError("Invalid costume resource hash")
        if asset_digest(path, file_state(path)) != recorded:
            raise ValueError("Costume resource hash mismatch")


def trusted_assets(pet):
    if FROZEN:
        return paths.anchors(json.loads(MANIFEST.read_text("utf8"), object_pairs_hook=paths.unique))
    return paths.hashes(getattr(pet, "wardrobe_assets", None), paths.FILES)


def decode_costume(base, folder, atlas_path, *, stream=None):
    from PySide6.QtGui import QImageReader
    reader = QImageReader(str(atlas_path))
    size = reader.size()
    del reader
    if not (626 <= size.width() <= 2048 and 313 <= size.height() <= 2048):
        raise ValueError("Invalid costume atlas")
    atlas = QImage(str(atlas_path))
    if atlas.size() != size or not all(visible_image(atlas.copy(x, 0, 313, 313)) for x in (0, 313)):
        raise ValueError("Empty costume pose")
    pack = costume_pack(folder, base, stream=stream) if stream is not None else costume_pack(folder, base)
    if any(pack.tracks[name].ends != track.ends for name, track in base.tracks.items()):
        raise ValueError("Costume timing mismatch")
    with pack.batch_reader():
        for name, track in pack.tracks.items():
            first = next((i for i, frame in enumerate(track.frames) if frame[1]), 0)
            pack.decode(name, first)
    return pack, atlas


def _source(pet, key, external, *, lock_frames=False):
    root = ROOT
    if external:
        user = paths.user_wardrobe_root(getattr(pet, "preferences", None))
        rev = paths.active(user, ROOT).get(key)
        if not rev:
            raise FileNotFoundError(key)
        root = user / "versions" / rev
    names = paths.members(key)
    files = [root / name for name in names]
    states = []
    if external or FROZEN:
        present = [paths.local(p, missing=True) is not None for p in files]
        if not all(present):
            if external or any(present):
                raise ValueError("Incomplete costume")
            raise FileNotFoundError(key)
    for path in files:
        if not external and not FROZEN and path != files[0] and not path.exists():
            states.append(None)
        else:
            states.append(file_state(path))
    locked_stream = None
    try:
        if external or FROZEN:
            if external:
                expected = trusted_assets(pet)
            else:
                doc = json.loads(MANIFEST.read_text("utf8"), object_pairs_hook=paths.unique)
                if isinstance(doc, dict) and doc.get("asset_layout") == "wardrobe-v1" and "wardrobe_assets" not in doc:
                    expected = doc["assets"]
                else:
                    expected = paths.anchors(doc)
            for idx, (name, path, state) in enumerate(zip(names, files, states)):
                if external and idx == 2 and lock_frames:
                    locked_stream = paths.open_locked_readonly(path)
                    actual = paths.stream_digest(locked_stream)
                elif external:
                    with paths.open_locked_readonly(path) as handle:
                        actual = paths.stream_digest(handle)
                else:
                    actual = asset_digest(path, state)
                if actual != expected[name] or file_state(path) != state:
                    raise ValueError("Costume hash mismatch")
        elif lock_frames and files[2].exists():
            locked_stream = paths.open_locked_readonly(files[2])
    except Exception:
        if locked_stream is not None:
            locked_stream.close()
        raise
    return ("external" if external else "builtin", root, files[0], tuple(states)), locked_stream


def checked_pack(pet, key, *, cached=False, publish=True, keep_stream=False):
    if key == "original":
        return pet.base_pack
    from tools import rig_v19_r5 as rig
    if not hasattr(pet, "_verified_costumes"):
        pet._verified_costumes = {}
    if not hasattr(pet, "_checked_layers"):
        pet._checked_layers = {}
    pet._verified_costumes.pop(key, None)
    pet._checked_layers.pop(key, None)
    failure = None
    for external in (False, True):
        stream = None
        pack = None
        try:
            source, stream = _source(pet, key, external, lock_frames=keep_stream and external)
            _, root, atlas_path, states = source
            if cached and not keep_stream and pet._cards.get(key, (None,))[0] == source:
                pet._verified_costumes[key] = source
                return None
            pack, atlas = decode_costume(pet.base_pack, root / "v19-polish" / key, atlas_path, stream=stream)
            if any(state and file_state(state[0]) != state for state in states):
                raise ValueError("Costume atlas changed during refresh")
            try:
                built = rig.layers(STYLES[key], atlas=atlas, state=states[0],
                                   atlas_path=atlas_path, source=source, publish=publish)
            except TypeError:
                built = rig.layers(STYLES[key], atlas=atlas, state=states[0])
            pet._verified_costumes[key] = source
            pet._checked_layers[key] = built
            if not keep_stream and hasattr(pack, "close"):
                pack.close()
            return pack
        except RESOURCE_ERRORS as exc:
            if pack is not None and hasattr(pack, "close"):
                pack.close()
            elif stream is not None:
                stream.close()
            if failure is None or isinstance(failure, FileNotFoundError):
                failure = exc
    raise failure


def costume_status(pet, key):
    try:
        checked_pack(pet, key, publish=False, keep_stream=False)
        return "available"
    except FileNotFoundError:
        return "missing"
    except RESOURCE_ERRORS:
        return "damaged"


def wear(pet, key, match):
    pack = pet.base_pack
    worn_layers = None
    if pet.costume != key or key != "original":
        from tools import rig_v19_r5 as rig
        previous = rig._prepared.get(STYLES.get(key))
        try:
            pack = checked_pack(pet, key, publish=True, keep_stream=True)
            source = getattr(pet, "_verified_costumes", {}).get(key)
            worn_layers = getattr(pet, "_checked_layers", {}).get(key)
            track = pack.tracks[pet.action]
            index = pet.frame[1] if pet.frame and pet.frame[0] == pet.action else 0
            pack.decode(pet.action, min(index, len(track.frames) - 1))
        except RESOURCE_ERRORS:
            if pack is not pet.base_pack and hasattr(pack, "close"):
                pack.close()
            if key in STYLES:
                if previous is None:
                    rig._prepared.pop(STYLES[key], None)
                else:
                    rig._prepared[STYLES[key]] = previous
            return False
    else:
        source = None
    if pet.costume != key or getattr(pet, "costume_source", None) != source:
        pet.buffer.close()
        pet.costume_source = source
        pet.costume_layers = worn_layers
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
    else:
        if pack is not pet.base_pack and pack is not pet.pack and hasattr(pack, "close"):
            pack.close()
        if worn_layers is not None:
            pet.costume_layers = worn_layers
    pet.costume_accent = ACCENTS.get(key) if match else None
    focus = getattr(getattr(pet, "controls", None), "focus_session", None)
    if focus:
        focus.sync()
    if hasattr(pet, "stars"):
        for surface in pet.stars.windows.values():
            surface.update()
    return True


def pose(pet, action, index, point, *, phase=None, life=None):
    from costume_motion import draw
    bound = getattr(pet, "costume_layers", None)
    if life is not None:
        count = len(pet.pack.tracks[action].frames)
        t = min(1., max(0., float(phase))) if phase is not None else index / max(1, count - 1)
        gaze = None if action == "tail_glance" else life.gaze
        key = (pet.costume, action, round(t, 4), round(life.clock, 4), life.interrupted)
        if key == pet.pose_key:
            return pet.pose_image, False
        pet.pose_image = draw(None, 1, action, t, STYLES[pet.costume], gaze, life, prepared=bound)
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
    pet.pose_image = draw(None, 1, action, index/max(1, count-1), STYLES[pet.costume], gaze, prepared=bound)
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


def card_image(pet, key):
    # At most one successful thumbnail per costume for this pet and base.
    if getattr(pet, "_card_base", None) is not pet.base_pack:
        pet._card_base = pet.base_pack
        pet._cards = {}
    if key == "original":
        state = file_state(pet.base_pack.path)
        cached = pet._cards.get(key)
        if cached and state == cached[0]:
            return cached[1]
    previous_layers = None
    if key != "original":
        from tools import rig_v19_r5 as _rig
        previous_layers = _rig._prepared.get(STYLES[key])
    try:
        if key != "original":
            if checked_pack(pet, key, cached=True) is None:
                return pet._cards[key][1]
            state = getattr(pet, "_verified_costumes", {}).get(key)
        image = thumbnail(pet, key)
        if not visible_image(image):
            raise ValueError("Empty costume thumbnail")
    except RESOURCE_ERRORS:
        if key != "original":
            if previous_layers is None:
                _rig._prepared.pop(STYLES[key], None)
            else:
                _rig._prepared[STYLES[key]] = previous_layers
        raise
    if state is not None:
        pet._cards[key] = state, image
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
        title = QLabel("星穹衣橱")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        self.heading = QLabel()
        self.heading.setObjectName("dialogSubtitle")
        layout.addWidget(self.heading)
        cards = QHBoxLayout()
        cards.setSpacing(8)
        layout.addLayout(cards)
        self.group = QButtonGroup(self)
        self.unavailable = set()
        for i, key in enumerate(COSTUMES):
            b = QToolButton()
            b.setText(LABELS[i])
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(128, 128))
            b.setFocusPolicy(Qt.StrongFocus)
            self.group.addButton(b, i)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            b.setMinimumWidth(146)
            cards.addWidget(b, 1)
        self.match = StyledCheckBox("额度星盘与 Token 面板跟随服装配色")
        self.match.setChecked(pet.preferences.options.match_colors)
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(self.match)
        row.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("ghostButton")
        self.apply = QPushButton("应用造型")
        self.apply.setObjectName("apply")
        self.apply.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(self.apply)
        cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(self.commit)
        self.group.idClicked.connect(self.preview)
        self.match.toggled.connect(lambda: self.preview(self.group.checkedId(), move_focus=False))
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        layout.addWidget(self.notice)
        self.missing = set()
        self.pending_close = False
        self.job = None
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.finish_update)
        self.import_btn = QPushButton("导入造型包…")
        self.remove_btn = QPushButton("移除外部造型…")
        self.import_btn.clicked.connect(self.import_pack)
        self.remove_btn.clicked.connect(self.remove_pack)
        actions = QHBoxLayout()
        actions.addWidget(self.import_btn)
        actions.addWidget(self.remove_btn)
        actions.addStretch()
        layout.addLayout(actions)
        self.reload_cards()
        if not any(b.isEnabled() for b in self.group.buttons()):
            cancel.setFocus()

    def external(self):
        try:
            return paths.active(paths.user_wardrobe_root(self.pet.preferences), ROOT)
        except RESOURCE_ERRORS:
            return {}

    def reload_cards(self):
        self.unavailable.clear()
        self.missing.clear()
        for i, key in enumerate(COSTUMES):
            button = self.group.button(i)
            button.setText(LABELS[i])
            button.setEnabled(True)
            button.setAccessibleName(LABELS[i])
            button.setToolTip("")
            try:
                image = card_image(self.pet, key)
                button.setIcon(QIcon(QPixmap.fromImage(image)))
            except RESOURCE_ERRORS as error:
                if isinstance(error, FileNotFoundError):
                    self.missing.add(i)
                button.setIcon(QIcon())
                self.disable_costume(i)
        self.remove_btn.setVisible(bool(self.external()))
        self.preview(COSTUMES.index(self.pet.costume))

    def import_pack(self):
        if self.job:
            self.job.cancel.set()
            return
        path, _ = QFileDialog.getOpenFileName(self, "导入造型包", "", "造型包 (*.zip)",
                                                 options=QFileDialog.DontResolveSymlinks)
        if path:
            self.start_update(Path(path))

    def remove_pack(self):
        keys = self.external()
        if self.job or not keys:
            return
        if QMessageBox.question(self, "移除外部造型", "移除全部已导入造型？正在使用的外部造型将切回星穹礼服。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.start_update(None, tuple(keys))

    def start_update(self, archive, remove=()):
        from wardrobe_pack import Update
        from concurrent.futures import ThreadPoolExecutor
        if self.job:
            return
        try:
            trusted = trusted_assets(self.pet) if archive else None
        except RESOURCE_ERRORS:
            self.notice.setText("缺少可信造型清单，无法导入。")
            return
        self.job = Update(paths.user_wardrobe_root(self.pet.preferences), ROOT,
                          trusted, self.pet.base_pack.path.parent)
        self.generation = getattr(self.pet, "_wardrobe_generation", 0) + 1
        self.pet._wardrobe_generation = self.generation
        for control in [self.match, self.apply, self.remove_btn, *self.group.buttons()]:
            control.setEnabled(False)
        self.notice.setText("正在验证造型包…" if archive else "正在移除…")
        self.import_btn.setText("取消操作")
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.future = self.worker.submit(self.job.prepare, archive, remove)
        self.poll.start(60)

    def finish_update(self):
        if not self.future.done():
            return
        self.poll.stop()
        self.worker.shutdown()
        job, self.job = self.job, None
        try:
            self.future.result()
            if self.generation != self.pet._wardrobe_generation or getattr(self.pet, "closing", False):
                job.cancel.set()
            job.commit(self.pet)
            text = "造型包已更新"
        except InterruptedError:
            text = "操作已取消"
        except RuntimeError:
            text = "恢复失败，请检查造型及设置"
        except Exception:
            text = "更新失败，请检查造型包版本、文件占用或写入权限。"
        self.import_btn.setText("导入造型包…")
        self.match.setEnabled(True)
        self.remove_btn.setEnabled(True)
        self.reload_cards()
        self.notice.setText(text)
        if self.pending_close:
            self.reject()

    def done(self, result):
        if self.job:
            self.pending_close = True
            self.job.cancel.set()
            return
        super().done(result)

    def disable_costume(self, i):
        self.unavailable.add(i)
        button = self.group.button(i)
        reason = "未安装造型包" if i in self.missing else "资源损坏"
        name = f"{LABELS[i]} · {reason}"
        button.setText(LABELS[i] + (" · 未安装" if i in self.missing else " · 损坏"))
        button.setAccessibleName(name)
        button.setToolTip(reason)
        button.setEnabled(False)

    def preview(self, i, *, move_focus=True):
        current = COSTUMES.index(self.pet.costume)
        if i >= 0 and i not in self.unavailable:
            if wear(self.pet, COSTUMES[i], self.match.isChecked()):
                current = i
            else:
                self.disable_costume(i)
        selected = self.group.button(current)
        self.group.setExclusive(False)
        for button in self.group.buttons():
            button.setChecked(button is selected and selected.isEnabled())
        self.group.setExclusive(True)
        self.apply.setEnabled(selected.isEnabled())
        focus = selected if selected.isEnabled() else next((b for b in self.group.buttons() if b.isEnabled()), None)
        if focus and move_focus:
            focus.setFocus()
        self.heading.setText(f"当前试穿 · {LABELS[current]}")
        notices = []
        for label, indices in (("未安装造型包", self.missing), ("资源损坏", self.unavailable - self.missing)):
            if indices:
                notices.append(label + " · " + "、".join(LABELS[i] for i in sorted(indices)))
        self.notice.setText("  ".join(notices))
        self.style_for(COSTUMES[current])

    def style_for(self, key):
        theme = self.pet.preferences.options.theme
        self.match.set_theme(theme)
        bg, soft, border, ink, muted, accent, _, _ = PALETTES[theme]
        if key in ACCENTS:
            accent = ACCENTS[key][theme == "light"]
        self.setStyleSheet(f"""
            QDialog {{background:{bg}}}
            QWidget {{color:{ink}; font:14px "Microsoft YaHei UI"}}
            QLabel#dialogTitle {{font-size:20px;font-weight:600}}
            QLabel#dialogSubtitle {{color:{muted}}}
            QPushButton#ghostButton {{background:transparent}}
            QToolButton, QPushButton {{background:{soft};border:2px solid {soft};border-radius:10px;padding:7px 3px}}
            QToolButton:hover, QPushButton:hover {{border-color:{muted}}}
            QToolButton:checked {{border:2px solid {accent};color:{accent}}}
            QToolButton:disabled, QPushButton:disabled {{color:{muted};border-color:{soft}}}
            QToolButton:focus {{border-color:{ink};border-style:solid}}
            QPushButton {{padding:7px 17px}}
            QPushButton#apply {{background:{accent};color:{bg};font-weight:bold;border-color:{accent}}}
            QPushButton#apply:disabled {{background:{soft};color:{muted};border-color:{soft}}}
            QPushButton:focus {{border-color:{ink}}}
        """)

    def commit(self):
        if not self.apply.isEnabled():
            return
        prefs = self.pet.preferences
        if prefs.save(replace(prefs.options, costume=self.pet.costume, match_colors=self.match.isChecked())):
            self.accept()
        else:
            self.heading.setText("保存失败，请重试或取消试穿")

    def reject(self):
        if self.job:
            self.pending_close = True
            self.job.cancel.set()
            return
        options = self.pet.preferences.options
        if not wear(self.pet, options.costume, options.match_colors):
            fallback = options.costume != "original" and wear(self.pet, "original", options.match_colors)
            text = (
                "原造型资源不可用，已临时切回原版造型，已保存设置保持不变。"
                if fallback else
                "原造型资源不可用，未能恢复原造型，已保存设置保持不变。"
            )
            self.notice.setText(text)
            QMessageBox.warning(self, "星穹衣橱", text)
        super().reject()

"""Native Qt layered character model and original-costume helpers."""
from collections import OrderedDict
from functools import lru_cache
from math import sin
from PySide6.QtCore import QPointF as V, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QTransform
from pupil_follow import Pupils, centres
from tools.rig_v19_r5 import poly

_TORSO_CACHE: OrderedDict = OrderedDict()
_TORSO_CACHE_LIMIT = 8

fmt = QImage.Format_RGBA8888_Premultiplied
_CLASSIC_SHAPES = (
    [(112,27),(149,33),(156,51),(131,73),(111,65)],
    [(184,42),(221,22),(222,61),(202,70)],
    [(48,146),(94,149),(98,199),(118,203),(110,224),(46,222)],
    [(150,142),(137,135),(125,154),(108,174),(96,180),(100,200),(124,204),(146,171)],
    [(208,134),(222,149),(235,168),(257,179),(254,200),(228,204),(204,161)],
)


def pivot(p, x, y, angle, dx=0., dy=0.):
    p.translate(x+dx, y+dy)
    p.rotate(angle)
    p.translate(-x, -y)


def neck(p, life, cx, cy):
    pivot(p, cx, cy, life.head.x, life.head.x*.33, life.nod.x)


def _padded_rect(path, width=320, height=320):
    return path.boundingRect().adjusted(-2, -2, 2, 2).toAlignedRect().intersected(QRect(0, 0, width, height))


@lru_cache(32)
def _torso_geom(cx, cy):
    head = poly([(cx-103,0),(cx+103,0),(cx+103,cy-32),(cx+44,cy-15),
                 (cx+20,cy-1),(cx-20,cy-1),(cx-46,cy-17),(cx-103,cy-32)])
    cut = QPainterPath()
    cut.addRect(QRectF(0,0,320,320))
    inner = QPainterPath()
    inner.addRect(QRectF(cx-48,0,96,cy-38))
    body_clip = cut.subtracted(inner)
    locks = []
    for sign in (-1, 1):
        x = cx + sign * 54
        lock = poly([(x,cy-32),(x+sign*65,cy-42),(x+sign*65,cy+41),
                     (x+sign*28,cy+41),(x+sign*12,cy+13)])
        locks.append((x, lock, _padded_rect(lock)))
    hem = poly([(cx-42,cy+41),(cx+39,cy+41),(cx+44,cy+73),
                (cx+18,cy+68),(cx,cy+72),(cx-42,cy+67)])
    return head, _padded_rect(head), body_clip, tuple(locks), hem, _padded_rect(hem)


def draw_part(p, image, path, x, y, angle, pad=1., rect=None):
    p.save()
    pivot(p, x, y, angle)
    p.setClipPath(path, Qt.IntersectClip)
    if rect is not None:
        r = rect.intersected(image.rect())
        if not r.isEmpty():
            rf = QRectF(r)
            p.drawImage(rf, image, rf)
    else:
        p.drawImage(0, 0, image)
    p.restore()


def _crop_clipped(image, clip_path, rect):
    r = rect.intersected(image.rect())
    if r.isEmpty():
        return None
    out = QImage(r.width(), r.height(), fmt)
    out.fill(0)
    qp = QPainter(out)
    qp.translate(-r.x(), -r.y())
    qp.setClipPath(clip_path)
    qp.drawImage(0, 0, image)
    qp.end()
    return out, r


def _cut_torso_layers(image, cx, cy, original):
    key = (image.cacheKey(), cx, cy, original)
    cached = _TORSO_CACHE.get(key)
    if cached is not None:
        _TORSO_CACHE.move_to_end(key)
        return cached
    head, head_rect, body_clip, locks, hem, hem_rect = _torso_geom(cx, cy)
    body_img = QImage(image.size(), fmt)
    body_img.fill(0)
    qp = QPainter(body_img)
    qp.setClipPath(body_clip)
    qp.drawImage(0, 0, image)
    qp.end()
    lock_imgs = []
    for x, lock_path, lock_rect in locks:
        cropped = _crop_clipped(image, lock_path, lock_rect)
        if cropped is not None:
            lock_imgs.append((x, cropped[0], cropped[1]))
    hem_item = None if original else _crop_clipped(image, hem, hem_rect)
    head_item = _crop_clipped(image, head, head_rect)
    entry = (body_img, tuple(lock_imgs), hem_item, head_item)
    _TORSO_CACHE[key] = entry
    while len(_TORSO_CACHE) > _TORSO_CACHE_LIMIT:
        _TORSO_CACHE.popitem(last=False)
    return entry


def torso(p, image, life, cx, cy, original=False):
    # Each lock pivots at its root. Start from a single opaque garment layer.
    body_img, lock_imgs, hem_item, head_item = _cut_torso_layers(image, cx, cy, original)
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#ffdabf'))
    p.drawRoundedRect(QRectF(cx-6,cy-15,12,20),4,4)
    p.restore()
    p.drawImage(0, 0, body_img)
    for j, (x, lock_img, lock_rect) in enumerate(lock_imgs):
        p.save()
        pivot(p, x, cy-22, life.hair[j].x*.72)
        p.drawImage(QRectF(lock_rect), lock_img)
        p.restore()
    # The original has an asymmetric hem above exposed leg and garter pixels.
    if hem_item is not None:
        hem_img, hem_rect = hem_item
        p.save()
        pivot(p, cx, cy+39, life.hem.x*.64)
        p.drawImage(QRectF(hem_rect), hem_img)
        p.restore()
    if head_item is not None:
        head_img, head_rect = head_item
        p.save()
        neck(p, life, cx, cy)
        p.drawImage(QRectF(head_rect), head_img)
        p.restore()


def cheeks(p, life, x, y):
    if life.smile < .02:
        return
    p.save()
    p.setPen(Qt.NoPen)
    for sign in (-1,1):
        for k in range(4):
            p.setBrush(QColor(255,103,132,round(life.smile*24)))
            p.drawEllipse(V(x+sign*24,y+11),11-k*1.8,5-k*.8)
    p.restore()


def classic_supported(pack) -> bool:
    return bool(
        pack
        and pack.size == 320
        and "idle" in pack.tracks
        and "blink" in pack.tracks
        and len(pack.tracks["blink"].frames) > 57
    )


def raster_frame(pack, name, index) -> QImage:
    track = pack.tracks[name]
    _, _, x, y, w, h, _ = track.frames[index]
    raw = pack.decode(name, index)
    image = QImage(320, 320, fmt)
    image.fill(0)
    if raw:
        p = QPainter(image)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s = track.scale * 320 / pack.size
        p.drawImage(
            QRectF(
                x*s + 160*(1-track.scale) + 320*track.offset[0],
                y*s + 320*(1-track.scale) + 320*track.offset[1],
                w*s,
                h*s,
            ),
            QImage(raw, w, h, 4*w, fmt),
        )
        p.end()
    return image


def build_classic_parts(pack):
    im = raster_frame(pack, "idle", 0)
    closed_eyes = raster_frame(pack, "blink", 57)
    body = im.copy()
    parts = []
    part_rects = []
    for points in _CLASSIC_SHAPES:
        path = poly(points)
        part, rect = _crop_clipped(im, path, _padded_rect(path))
        parts.append(part)
        part_rects.append(rect)
        p = QPainter(body)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillPath(path, Qt.black)
        p.end()
    return body, parts, closed_eyes.copy(148, 79, 63, 35), tuple(part_rects)


def _draw_cached_part(painter, target, image):
    # Older callers supply full-canvas layers with source coordinates in canvas space.
    source = target if image.width() == 320 else QRectF(image.rect())
    painter.drawImage(target, image, source)


def classic_frame(pack, life, parts_cache=None) -> QImage:
    cache = parts_cache if parts_cache is not None else build_classic_parts(pack)
    if len(cache) == 4:
        body, parts, closed_eyes, part_rects = cache
    else:
        body, parts, closed_eyes = cache
        part_rects = tuple(QRect(0, 0, 320, 320) for _ in parts)
    out = QImage(320, 320, fmt)
    out.fill(0)
    p = QPainter(out)
    p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
    try:
        for j, (x, y) in enumerate(((137,57),(204,55),(111,208))):
            p.save()
            if j < 2:
                neck(p, life, 179, 124)
            pivot(p, x, y, (life.ears[j].x*.58 if j < 2 else life.tail.x*.65))
            rf = QRectF(part_rects[j])
            _draw_cached_part(p, rf, parts[j])
            p.restore()
        torso(p, body, life, 179, 124, True)
        p.save()
        neck(p, life, 179, 124)
        pupils = Pupils()
        pupils.offsets = tuple((life.gaze[0]*v, life.gaze[1]*1.45) for v in (1.7, 1.35))
        if life.blink > .42 or (life.mood == "relieved" and life.mood_left > 1.23):
            p.save()
            lids = QPainterPath()
            lids.addEllipse(QRectF(150, 81, 59, 31))
            p.setClipPath(lids)
            lid_rect = QRectF(148, 79, 63, 35)
            _draw_cached_part(p, lid_rect, closed_eyes)
            p.restore()
        else:
            pupils.paint(p, body, QRectF(0, 0, 320, 320), 320, centres("idle", 0))
        cheeks(p, life, 179, 99)
        p.restore()
        for j, (x, y) in enumerate(((143,144),(211,144))):
            p.save()
            effort = life.reach.x*(9+5*sin(9*(life.clock-life.grab_time)+j*2))
            pivot(p, x, y, life.sleeve.x*.38+effort*(1-2*j), 0, -.6*life.breath)
            rf = QRectF(part_rects[3+j])
            _draw_cached_part(p, rf, parts[3+j])
            p.restore()
    finally:
        p.end()
    return out


def body_transform(width, life):
    scale = width / 320.0
    angle = round(.72 * life.spine.x + .66 * life.swing.x, 1)
    dx = round(1.45 * life.spine.x * scale * 8) / 8
    dy = round((life.bounce.x - 1.25 * life.breath) * scale * 8) / 8
    transform = QTransform()
    pivot(transform, 160 * scale, 150 * scale, angle, dx, dy)
    return transform


def live_pose_key(life, *, phase=None, track="idle"):
    """Sample the inputs in visible units instead of invalidating on the life clock."""
    rigged = phase is not None
    relieved = life.mood == "relieved" and life.mood_left > 1.23
    live_blink = not rigged or track == "idle"
    lids_closed = relieved or (live_blink and life.blink > (.5 if rigged else .42))
    gaze = () if (lids_closed or track == "tail_glance") else life.gaze
    values = (life.head.x, life.nod.x, life.tail.x, life.sleeve.x, life.breath,
              *(ear.x for ear in life.ears), *(lock.x for lock in life.hair))
    # Only an extended arm uses elapsed time between otherwise identical poses.
    reach = life.reach.x
    strength, base, step = (16, 38, 2.3) if rigged else (5, 9, 2)
    effort = tuple(round(reach * (base + strength * sin(9 * (life.clock - life.grab_time) + j * step)), 1)
                   for j in range(2))
    shared = (tuple(round(value, 1) for value in values), tuple(round(v, 2) for v in gaze),
              lids_closed, round(life.smile * 24) if life.smile >= .02 else 0, effort)
    if not rigged:
        return shared
    return (shared, track, round(phase, 3), round(life.spine.x, 1), round(life.hem.x, 1),
            round(reach, 3), life.held, relieved, life.mood == "startled",
            round(life.release_mix, 3), round(life.blink, 3) if life.interrupted and track != "idle" else None)

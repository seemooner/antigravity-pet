import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lz4 import block
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from motion import MotionPack
from pet_layers import body_transform, live_pose_key
from pet_life import Life
from pet_preferences import COSTUMES
from pet_v01 import Pet
from tools import rig_v19_r5
from transitions import Entry
import wardrobe


def make_pack(root, *, classic=False, scale=.78, offset=(.08, -.05)):
    root.mkdir()
    image = QImage(180, 245, QImage.Format_RGBA8888_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    for x, y in ((105, 65), (10, 145), (52, 20), (120, 182)):
        painter.fillRect(x - 7, y - 7, 14, 14, QColor("white"))
    painter.end()
    pixels = block.compress(bytes(image.constBits()), store_size=False)
    (root / "frames.bin").write_bytes(pixels)
    frame = [0, len(pixels), 70, 25, 180, 245, 1000]
    tracks = {name: {"scale": scale, "offset": offset, "frames": [frame]}
              for name in ("idle", "lift", "hold", "land", "quota", "blink")}
    if classic:
        tracks["blink"]["frames"] *= 58
    (root / "index.json").write_text(json.dumps({"schema": 1, "size": 320, "tracks": tracks}), "utf8")
    return MotionPack(root)


class CountingPet(Pet):
    def __init__(self, *args, **kwargs):
        self.updates_requested = 0
        self.dpr = 1.
        super().__init__(*args, **kwargs)

    def update(self, *args):
        self.updates_requested += 1
        super().update(*args)

    def devicePixelRatioF(self):
        return self.dpr


class RenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_pet(self, *, classic=False):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        pet = CountingPet(make_pack(root / "pack", classic=classic), companion_path=root / "companion.json")
        self.addCleanup(pet.close)
        pet.ambient_enabled = False
        pet.show()
        pet.timer.stop()
        pet.switching_costume = True
        return pet, root

    def paint(self, pet):
        image = QImage(pet.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(0)
        pet.render(image, QPoint())
        return image

    def test_live_idle_has_no_raster_jobs_or_extra_boundary_ticks(self):
        pet, _ = self.make_pet(classic=True)
        self.assertFalse(pet.buffer.jobs)
        with patch("pet_v01.next_delay", return_value=1), patch.object(pet, "schedule") as schedule:
            pet.update_frame()
            schedule.assert_called_with(33)
            pet._last_cursor_moved_ns = time.perf_counter_ns()
            pet.update_frame()
            schedule.assert_called_with(16)
        self.assertFalse(pet.buffer.jobs)

    def test_raster_idle_keeps_source_clock(self):
        pet, _ = self.make_pet()
        self.assertTrue(pet.buffer.jobs)
        with patch("pet_v01.next_delay", return_value=7), patch.object(pet, "schedule") as schedule:
            pet.update_frame()
            schedule.assert_called_with(7)

    def test_stationary_classic_avoids_repaint_and_keeps_live_inputs(self):
        pet, _ = self.make_pet(classic=True)
        with patch.object(pet, "advance_life", side_effect=lambda: setattr(pet.life, "clock", pet.life.clock + .02)):
            pet.update_frame()
            self.paint(pet)
            original = pet.frame[2]
            requests = pet.updates_requested
            for _ in range(30):
                pet.update_frame()
            self.assertIs(pet.frame[2], original)
            self.assertEqual(pet.updates_requested, requests)
            for change in (lambda: setattr(pet.life, "breath", .75),
                           lambda: setattr(pet.life, "blink", .8),
                           lambda: setattr(pet.life, "blink", 0.),
                           lambda: setattr(pet.life.eyes[0], "x", .5)):
                before = pet.frame[2]
                change()
                pet.update_frame()
                self.assertIsNot(pet.frame[2], before)
            self.assertEqual(pet.updates_requested - requests, 4)

    def test_rig_cache_uses_phase_and_visible_life_inputs(self):
        life = Life()
        baseline = live_pose_key(life, phase=.2)
        life.clock += .1
        self.assertEqual(live_pose_key(life, phase=.2), baseline)
        self.assertNotEqual(live_pose_key(life, phase=.3), baseline)
        life.eyes[0].x = .5
        self.assertNotEqual(live_pose_key(life, phase=.2), baseline)
        life.blink = .9
        closed = live_pose_key(life, phase=.2)
        life.eyes[0].x = -.5
        self.assertEqual(live_pose_key(life, phase=.2), closed)

    def test_hit_testing_uses_last_paint_transform_and_source_canvas(self):
        pet, _ = self.make_pet()
        with patch.object(pet, "advance_life"):
            pet.update_frame()
            for size in (256, 320):
                pet.set_pet_size(size)
                for swing in (-38., 42.):
                    with self.subTest(size=size, swing=swing):
                        pet.life.swing.x, pet.life.bounce.x, pet.life.spine.x = swing, -12, 5
                        transform = body_transform(size, pet.life)
                        target = pet.image_rect(pet.frame)
                        rendered = self.paint(pet)
                        pet.life.swing.x = -swing
                        for x, y, region in ((105, 65, "head"), (10, 145, "tail"), (52, 20, "ears"),
                                             (120, 182, "body"), (80, 115, None)):
                            view = transform.map(QPointF(target.x() + x * target.width() / 180,
                                                         target.y() + y * target.height() / 245))
                            self.assertEqual(pet.region_at(view), region)
                            self.assertEqual(rendered.pixelColor(view.toPoint()).alpha() >= 36, region is not None)

    def test_bridge_hit_tracks_visible_outgoing_and_incoming_positions(self):
        pet, _ = self.make_pet()
        with patch.object(pet, "advance_life"):
            pet.update_frame()
        pet.entry = Entry(0, .14, 0, 140)
        pet.source_frame = pet.frame
        pet.mix = .5
        pet.life.swing.x = 28
        body = body_transform(pet.width(), pet.life)
        target = pet.image_rect(pet.frame)
        rendered = self.paint(pet)
        for layer in pet.bridge_targets(target):
            head = body.map(QPointF(layer.x() + 105 * layer.width() / 180,
                                   layer.y() + 65 * layer.height() / 245))
            self.assertGreaterEqual(rendered.pixelColor(head.toPoint()).alpha(), 36)
            self.assertEqual(pet.region_at(head), "head")
        seam = body.map(QPointF(target.x() + 105 * target.width() / 180,
                               target.y() + 65 * target.height() / 245))
        self.assertIsNone(pet.region_at(seam))

        pet.source_surface = pet.composite
        pet._source_hit = pet._paint_hit
        pet.entry = Entry(0, 0, .12, 140)
        pet.mix = .5
        self.paint(pet)
        for x_shift in (-.07, .07):
            head = body.map(QPointF(target.x() + 105 * target.width() / 180 + x_shift * pet.width(),
                                   target.y() + 65 * target.height() / 245 + .06 * pet.height()))
            self.assertEqual(pet.region_at(head), "head")

    def test_bridge_reuses_dpi_surfaces_and_pins_interrupted_sources(self):
        pet, _ = self.make_pet()
        with patch.object(pet, "advance_life"):
            pet.update_frame()
        pet.entry = Entry(0, .035, .01, 140)
        pet.source_frame = pet.frame
        target = pet.image_rect(pet.frame)
        for dpr in (1, 1.25, 1.5, 2):
            pet.dpr = dpr
            first = None
            for i in range(1, 21):
                pet.mix = i / 21
                surface = pet.bridge_image(pet.bridge_targets(target))
                if first is None:
                    first = surface
                self.assertIs(surface, first)
            self.assertEqual(surface.width(), round(pet.width() * dpr))
            self.assertEqual(surface.devicePixelRatio(), dpr)
        key = surface.cacheKey()
        pet.source_surface = surface
        next_surface = pet.bridge_image(pet.bridge_targets(target))
        self.assertIsNot(next_surface, surface)
        self.assertEqual(surface.cacheKey(), key)
        self.assertIs(pet.bridge_image(pet.bridge_targets(target)), next_surface)
        pet.set_pet_size(320)
        resized = pet.bridge_image(pet.bridge_targets(pet.image_rect(pet.frame)))
        self.assertEqual(resized.width(), 640)
        self.assertEqual(surface.cacheKey(), key)

    def test_entry_progress_tracks_elapsed_time(self):
        pet, _ = self.make_pet()
        with patch.object(pet, "advance_life"):
            pet.update_frame()
            pet.entry, pet.source_frame, pet.entry_started_ms = Entry(0, 0, 0, 140), pet.frame, 100
            for now, expected in ((100, 0), (135, .15625), (170, .5), (240, 1)):
                with patch.object(pet, "now_ms", return_value=now):
                    pet.update_frame()
                self.assertAlmostEqual(pet.mix, expected)

    def test_five_costumes_stay_visible_through_100_synthetic_switches(self):
        pet, root = self.make_pet(classic=True)
        rig_v19_r5.layers.cache_clear()
        self.addCleanup(rig_v19_r5.layers.cache_clear)
        (root / "v19-poses").mkdir()
        for index in range(4):
            atlas = QImage(626, 313, QImage.Format_RGBA8888_Premultiplied)
            atlas.fill(0)
            painter = QPainter(atlas)
            for dx in (0, 313):
                painter.fillRect(105 + dx, 33, 108, 246, QColor.fromHsv(index*45, 190, 210))
            painter.end()
            self.assertTrue(atlas.save(str(root / "v19-poses" / f"{index}.png")))
        with patch.object(wardrobe, "ROOT", root), patch.object(rig_v19_r5, "root", root / "v19-poses"), \
             patch.object(wardrobe, "costume_pack", return_value=pet.base_pack), patch.object(pet, "advance_life"):
            for i in range(100):
                costume = COSTUMES[(i + 1) % 5]
                self.assertTrue(wardrobe.wear(pet, costume, False))
                self.assertTrue(pet._live_frame)
                self.assertFalse(pet.frame[2].isNull())
                rendered = self.paint(pet)
                self.assertTrue(any(rendered.constBits()[3::4]), costume)
        self.assertLessEqual(len(pet._bridge_buffers), 2)

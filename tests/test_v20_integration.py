"""V2.0 P6 integration tests: Life physics, classic layers, and five-costume Pet runtime."""
from dataclasses import replace
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from lz4 import block
from PySide6.QtCore import QPoint, QRectF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from action_state import Action, Phase
from motion import MotionPack
from pet_layers import build_classic_parts, classic_frame, classic_supported
from pet_life import Life
from pet_preferences import COSTUMES, Preferences
from pet_v01 import Pet
from transitions import Entry, PoseEntries
from wardrobe import wear

REAL_ASSETS = Path(__file__).resolve().parents[1] / "out" / "v184-final" / "package" / "AntigravityPet" / "assets"


def _make_small_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((120, 80, 220, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    frame = [[0, len(chunk), 0, 0, 1, 1, 33]]
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": list(frame)}
        for name in ("idle", "lift", "hold", "land", "quota", "blink")
    }
    for side in ("left", "right"):
        tracks[f"edge_enter_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 21}
        tracks[f"edge_peek_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 78}
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


class LifeUnitTests(unittest.TestCase):
    def test_grab_idempotent_drop_and_release_mix(self):
        life = Life()
        life.advance(0.1, (100.0, -40.0))
        self.assertEqual(life.release_mix, 0.0)
        life.grab(interrupt=True)
        self.assertTrue(life.held)
        self.assertTrue(life.interrupted)
        self.assertTrue(life.is_active())
        first = (life.swing.v, life.grab_time, life.interrupt_time)
        life.advance(0.085, (100.0, -40.0))
        life.advance(0.085, (100.0, -40.0))
        mid_mix = life.release_mix
        self.assertTrue(0.35 < mid_mix < 0.65)
        life.grab(interrupt=True)
        self.assertEqual((life.swing.v, life.grab_time, life.interrupt_time), (life.swing.v, first[1], first[2]))
        life.advance(0.10, (100.0, -40.0))
        life.advance(0.10, (100.0, -40.0))
        self.assertEqual(life.release_mix, 1.0)
        life.drop()
        self.assertFalse(life.held)
        self.assertEqual(life.mood, "relieved")
        self.assertGreater(life.bounce.v, 200.0)
        life.clear_interrupt()
        self.assertFalse(life.interrupted)
        self.assertEqual(life.release_mix, 0.0)
        for _ in range(180):
            life.advance(1 / 60, (0.0, 0.0))
        self.assertFalse(life.is_active())

    def test_quiet_mode_and_mood_sync_guards(self):
        life = Life()
        for _ in range(90):
            life.advance(1 / 60, (240.0, -120.0), quiet=True)
        self.assertLess(abs(life.gaze[0]), 0.01)
        self.assertLess(abs(life.gaze[1]), 0.01)
        self.assertLess(abs(life.ears[0].x), 2.5)
        noisy = Life()
        peak_quiet = peak_noisy = 0.0
        for _ in range(120):
            life.advance(1 / 60, (0.0, 0.0), quiet=True)
            noisy.advance(1 / 60, (0.0, 0.0), quiet=False)
            peak_quiet = max(peak_quiet, abs(life.ears[0].x))
            peak_noisy = max(peak_noisy, abs(noisy.ears[0].x))
        self.assertLess(peak_quiet, 2.5)
        self.assertGreater(peak_noisy, peak_quiet + 2.0)

        life.react_mood("happy")
        self.assertEqual(life.mood, "joy")
        life.react_mood("fond")
        self.assertEqual(life.mood, "joy")
        life.react_mood("surprised")
        self.assertEqual(life.mood, "startled")
        life.sync_mood("calm")
        self.assertEqual(life.mood, "startled")

        life.grab(interrupt=False)
        life.react_mood("shy")
        life.sync_mood("happy")
        self.assertEqual(life.mood, "startled")
        life.drop()
        life.react_mood("happy")
        self.assertEqual(life.mood, "relieved")


class ClassicLayersTests(unittest.TestCase):
    def test_classic_supported_small_pack(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "pack"
            _make_small_pack(root)
            self.assertFalse(classic_supported(MotionPack(root)))

    @unittest.skipUnless(REAL_ASSETS.is_dir(), "Local V1.9 assets not present")
    def test_classic_supported_and_renders_real_pack(self):
        pack = MotionPack(REAL_ASSETS)
        self.assertTrue(classic_supported(pack))
        parts = build_classic_parts(pack)
        life = Life()
        life.advance(0.1, (120.0, -30.0))
        img = classic_frame(pack, life, parts)
        self.assertFalse(img.isNull())
        self.assertEqual((img.width(), img.height()), (320, 320))

    @unittest.skipUnless(REAL_ASSETS.is_dir(), "Local V1.9 assets not present")
    def test_compact_layers_match_full_canvas(self):
        from PySide6.QtGui import QImage, QPainter
        from pet_layers import _CLASSIC_SHAPES, fmt, poly, raster_frame
        pack = MotionPack(REAL_ASSETS)
        compact = build_classic_parts(pack)
        body, parts, lids, rects = compact
        self.assertLess(sum(im.sizeInBytes() for im in [body, *parts, lids]), 600_000)
        idle = raster_frame(pack, "idle", 0)
        full = []
        for points, rect, part in zip(_CLASSIC_SHAPES, rects, parts, strict=True):
            image = QImage(320, 320, fmt)
            image.fill(0)
            painter = QPainter(image)
            painter.setClipPath(poly(points))
            painter.drawImage(0, 0, idle)
            painter.end()
            self.assertEqual(image.copy(rect), part)
            full.append(image)
        original = (body, full, raster_frame(pack, "blink", 57), rects)
        life = Life()
        for i in (0, 5, 29, 48, 59):
            life.ears[0].x, life.tail.x = i / 5, i / 2
            life.blink, life.head.x = i % 2, i / 25
            a = classic_frame(pack, life, compact)
            b = classic_frame(pack, life, original)
            # Qt interpolation can round a shifted texture coordinate by one level.
            self.assertLessEqual(max(abs(x-y) for x, y in zip(a.constBits(), b.constBits())), 1)


@unittest.skipUnless(REAL_ASSETS.is_dir(), "Local V1.9 assets not present")
class PetV20IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.pack = MotionPack(REAL_ASSETS)

    def _make_pet(self, tmp: Path, *, entries=None, **options):
        prefs = Preferences(tmp / "settings.ini")
        if options:
            prefs.save(replace(prefs.options, **options))
        pet = Pet(self.pack, entries=entries, preferences=prefs, companion_path=tmp / "companion.json")
        pet.controls.fullscreen_timer.stop()
        pet.ambient_enabled = False
        pet.show()
        QTest.qWait(40)
        return pet

    def _close_pet(self, pet):
        pet.close()
        QApplication.processEvents()

    def test_five_costumes_two_sizes_preserve_life_continuity(self):
        with TemporaryDirectory() as tmp:
            pet = self._make_pet(Path(tmp))
            try:
                life_ref = pet.life
                life_ref.advance(0.1, (160.0, -40.0))
                life_ref.swing.x = 3.5
                clock_before = life_ref.clock
                for size in (256, 320):
                    pet.set_pet_size(size)
                    for key in COSTUMES:
                        self.assertTrue(wear(pet, key, True), key)
                        pet.life_last_ns = time.perf_counter_ns() - 16_000_000
                        pet.update_frame()
                        pet.repaint()
                        self.assertIs(pet.life, life_ref)
                        self.assertGreaterEqual(pet.life.clock, clock_before)
                        self.assertTrue(pet._live_frame, key)
                        self.assertIsNotNone(pet.presented)
                        self.assertFalse(pet.presented[2].isNull())
                        self.assertEqual(pet.presented[4], (0, 0, 320, 320))
                        self.assertEqual(pet.image_rect(pet.presented), QRectF(0.0, 0.0, size, size))
            finally:
                self._close_pet(pet)

    def test_original_grab_lifecycle_no_scale_jump(self):
        with TemporaryDirectory() as tmp:
            pet = self._make_pet(Path(tmp))
            try:
                pet.set_pet_size(256)
                pet.update_frame()
                self.assertEqual(pet.image_rect(pet.frame), QRectF(0.0, 0.0, 256.0, 256.0))
                gesture = pet.machine.press((100, 100))
                pet.gesture = gesture
                pet.machine.move(gesture, (180, 100))
                pet.sync_action()
                pet.update_frame()
                self.assertEqual(pet.machine.update().action, Action.LIFT)
                self.assertTrue(pet.life.held)
                self.assertTrue(pet._live_frame)
                self.assertIsNone(pet.entry)
                self.assertEqual(pet.image_rect(pet.frame), QRectF(0.0, 0.0, 256.0, 256.0))
                pet.machine.release(gesture)
                pet.gesture = None
                pet.sync_action()
                pet.update_frame()
                self.assertFalse(pet.life.held)
                self.assertEqual(pet.life.mood, "relieved")
                self.assertEqual(pet.image_rect(pet.frame), QRectF(0.0, 0.0, 256.0, 256.0))
            finally:
                self._close_pet(pet)

    def test_mid_action_grab_rigged_and_original_handoff(self):
        with TemporaryDirectory() as tmp:
            pet = self._make_pet(Path(tmp))
            try:
                self.assertTrue(wear(pet, "rainbow", True))
                self.assertIsNotNone(pet.start_interaction("stretch_rub", manual=False))
                pet.machine._started = pet.machine._clock() - 2600
                pet.life_last_ns = time.perf_counter_ns() - 16_000_000
                pet.update_frame()
                self.assertEqual(pet.action, "stretch_rub")
                prev_wrists = [j[2] for j in pet.life.joints]
                self.assertEqual(len(prev_wrists), 2)
                self.assertTrue(all(w.y() < 120 for w in prev_wrists), prev_wrists)

                gesture = pet.machine.press((200, 200))
                pet.gesture = gesture
                pet.machine.move(gesture, (280, 200))
                pet.sync_action()
                self.assertEqual(pet.interrupt_track, "stretch_rub")
                self.assertTrue(pet.life.interrupted)
                self.assertTrue(pet.life.held)

                peak_step = 0.0
                for _ in range(30):
                    pet.life_last_ns = time.perf_counter_ns() - 16_000_000
                    pet.update_frame()
                    cur_wrists = [j[2] for j in pet.life.joints]
                    for old, new in zip(prev_wrists, cur_wrists):
                        peak_step = max(peak_step, math.hypot((new - old).x(), (new - old).y()))
                    prev_wrists = cur_wrists
                self.assertLess(peak_step, 12.0)
                self.assertIsNone(pet.interrupt_track)
                self.assertFalse(pet.life.interrupted)
                pet.machine.release(gesture)
                pet.gesture = None
                pet.sync_action()
                self.assertEqual(pet.life.mood, "relieved")
            finally:
                self._close_pet(pet)
            pet2 = self._make_pet(Path(tmp))
            try:
                self.assertTrue(wear(pet2, "original", True))
                self.assertIsNotNone(pet2.start_interaction("stretch_rub", manual=False))
                deadline = time.perf_counter() + 1.0
                while (not pet2.presented or pet2.presented[0] != "stretch_rub") and time.perf_counter() < deadline:
                    pet2.update_frame()
                    pet2.repaint()
                    QTest.qWait(10)
                self.assertEqual(pet2.presented[0], "stretch_rub")
                gesture = pet2.machine.press((200, 200))
                pet2.gesture = gesture
                pet2.machine.move(gesture, (280, 200))
                pet2.sync_action()
                self.assertIsNotNone(pet2.entry)
                self.assertEqual(pet2.entry.blend_ms, 140)
                pet2.update_frame()
                self.assertTrue(pet2._live_frame)
            finally:
                self._close_pet(pet2)

    def test_quiet_follow_cursor_dock_hide_mood_and_move_clamp(self):
        with TemporaryDirectory() as tmp:
            pet = self._make_pet(Path(tmp), activity="quiet", follow_cursor=False)
            try:
                pet.ambient_enabled = True
                for _ in range(25):
                    pet.life_last_ns = time.perf_counter_ns() - 16_000_000
                    pet.update_frame()
                self.assertLess(abs(pet.life.gaze[0]), 0.01)
                self.assertLess(abs(pet.life.gaze[1]), 0.01)

                pet.controls.preferences.save(replace(pet.controls.preferences.options, activity="standard", follow_cursor=True))
                pet.controls.apply_options()
                pet.record_companion("chat", cue="praise", track="shy")
                pet.start_chat_reaction("shy")
                pet.life_last_ns = time.perf_counter_ns() - 16_000_000
                pet.update_frame()
                self.assertEqual(pet.life.mood, "shy")

                pet.life.grab(interrupt=True)
                pet.interrupt_track = "shy"
                pet.hide()
                self.assertFalse(pet.life.held)
                self.assertFalse(pet.life.interrupted)
                self.assertIsNone(pet.interrupt_track)

                pet.show()
                pet.machine.finish_playback(pet.machine.update().animation_id)
                pet.sync_action()
                pet.life.grab(interrupt=True)
                pet.interrupt_track = "wave_both"
                pet.start_dock("left")
                self.assertFalse(pet.life.held)
                self.assertFalse(pet.life.interrupted)
                self.assertIsNone(pet.interrupt_track)
                pet.clear_dock()

                pet.move(100, 100)
                pet.origin = QPoint(100, 100)
                pet.grab_point = QPoint(100, 100)
                pet._drag_vel_time = time.perf_counter() - 0.008
                pet.move_toward(QPoint(900, 100))
                self.assertLessEqual(abs(pet._drag_vx), 1800.0)
                pet.life.grab(interrupt=False)
                for _ in range(10):
                    pet.life_last_ns = time.perf_counter_ns() - 16_000_000
                    pet.update_frame()
                self.assertLess(abs(pet.life.swing.x), 25.0)
            finally:
                self._close_pet(pet)

    def test_live_entry_map_and_settle_y_suppression_plus_hide_timer(self):
        sidecar = REAL_ASSETS / "pose-transitions.json"
        entries = PoseEntries(REAL_ASSETS / "index.json", sidecar)
        with TemporaryDirectory() as tmp:
            pet = self._make_pet(Path(tmp), entries=entries)
            try:
                for key in COSTUMES:
                    self.assertTrue(wear(pet, key, True), key)
                    pet.machine._begin(Action.IDLE, Phase.IDLE, pet.machine._clock())
                    pet.sync_action()
                    pet.update_frame()
                    pet.repaint()
                    gesture = pet.machine.press((200, 200))
                    pet.gesture = gesture
                    pet.machine.move(gesture, (280, 200))
                    pet.sync_action()
                    self.assertIsNone(pet.entry, f"{key} lift entry")
                    self.assertEqual(pet.settle_y, 0.0, f"{key} lift settle_y")
                    pet.update_frame()
                    pet.repaint()
                    pet.machine._begin(Action.HOVER, Phase.HOVERING, pet.machine._clock())
                    pet.sync_action()
                    self.assertIsNone(pet.entry, f"{key} hold entry")
                    self.assertEqual(pet.settle_y, 0.0, f"{key} hold settle_y")
                    pet.machine.release(gesture)
                    pet.gesture = None
                    pet.sync_action()
                    self.assertIsNone(pet.entry, f"{key} land entry")
                    self.assertEqual(pet.settle_y, 0.0, f"{key} land settle_y")
                    pet.machine._begin(Action.IDLE, Phase.IDLE, pet.machine._clock())
                    pet.sync_action()
                    self.assertIsNone(pet.entry, f"{key} idle entry")
                    self.assertEqual(pet.settle_y, 0.0, f"{key} idle settle_y")

                # Rigged mid-action grabs never leak entry or settle_y.
                self.assertTrue(wear(pet, "rainbow", True))
                for action in ("stretch_rub", "drink", "wave_both"):
                    pet.machine._begin(Action.IDLE, Phase.IDLE, pet.machine._clock())
                    pet.sync_action()
                    self.assertIsNotNone(pet.start_interaction(action, manual=False))
                    dur_ms = pet.pack.tracks[action].ends[-1]
                    pet.machine._started = pet.machine._clock() - int(dur_ms * 0.45)
                    pet.update_frame()
                    pet.repaint()
                    g = pet.machine.press((200, 200))
                    pet.gesture = g
                    pet.machine.move(g, (280, 200))
                    pet.sync_action()
                    self.assertIsNone(pet.entry, action)
                    self.assertEqual(pet.settle_y, 0.0, action)
                    pet.machine.release(g)
                    pet.gesture = None
                    pet.sync_action()

                # Non-live original mid-action grab uses clean 140ms crossfade and zero settle_y.
                pet.machine._begin(Action.IDLE, Phase.IDLE, pet.machine._clock())
                pet.sync_action()
                self.assertTrue(wear(pet, "original", True))
                self.assertIsNotNone(pet.start_interaction("stretch_rub", manual=False))
                deadline = time.perf_counter() + 1.0
                while (not pet.presented or pet.presented[0] != "stretch_rub") and time.perf_counter() < deadline:
                    pet.update_frame()
                    pet.repaint()
                    QTest.qWait(10)
                self.assertEqual(pet.presented[0], "stretch_rub")
                g = pet.machine.press((200, 200))
                pet.gesture = g
                pet.machine.move(g, (280, 200))
                pet.sync_action()
                self.assertEqual(pet.entry, Entry(0, 0.0, 0.0, 140))
                self.assertEqual(pet.settle_y, 0.0)

                # Hide during costume fade stops costume_timer cleanly.
                self.assertTrue(wear(pet, "soda", True))
                pet.repaint()
                self.assertTrue(pet.costume_timer.isActive() or pet.costume_start is not None)
                pet.hide()
                self.assertFalse(pet.costume_timer.isActive())
                self.assertIsNone(pet.costume_start)
            finally:
                self._close_pet(pet)


if __name__ == "__main__":
    unittest.main()

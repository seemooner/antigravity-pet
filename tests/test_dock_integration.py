from itertools import accumulate
import unittest

from dock_playback import DockPlayback, SLIDE_MS, supports_docking
from drag_position import clamp_origin
from motion import Track


def track(count):
    return Track((None,) * count, tuple(accumulate([33] * count)), 1, (0, 0))


class EdgePlaybackTests(unittest.TestCase):
    def test_measured_boundaries_and_matching_side(self):
        tracks = {"idle": track(96)}
        for side in ("left", "right"):
            tracks[f"edge_enter_{side}"] = track(21)
            tracks[f"edge_peek_{side}"] = track(78)
        self.assertTrue(supports_docking(tracks))
        for side in ("left", "right"):
            dock = DockPlayback(side, 0)
            rest = SLIDE_MS + 21 * 33
            self.assertFalse(dock.request_peek(tracks, 0))
            for moment, phase, name, index in ((SLIDE_MS - 1, "slide", "idle", 9),
                                               (SLIDE_MS, "enter", f"edge_enter_{side}", 0),
                                               (rest, "rest", f"edge_enter_{side}", 20)):
                frame = dock.sample(tracks, moment)
                self.assertEqual((frame.phase, frame.track, frame.index), (phase, name, index))
            self.assertTrue(dock.request_peek(tracks, rest))
            self.assertFalse(dock.request_peek(tracks, rest + 1))
            for index, phase in ((0, "extend"), (20, "extend"), (21, "peek"),
                                 (52, "peek"), (53, "return"), (77, "return")):
                frame = dock.sample(tracks, rest + index * 33)
                self.assertEqual((frame.phase, frame.track, frame.index),
                                 (phase, f"edge_peek_{side}", index))
            self.assertEqual(dock.sample(tracks, rest + 78 * 33).phase, "rest")
        del tracks["edge_peek_right"]
        self.assertFalse(supports_docking(tracks))

    def test_shared_boundaries_keep_mouse_offset_and_outer_edges_clamp(self):
        left = (-1920, 0, 0, 1040)
        right = (0, 0, 2560, 1400)
        self.assertEqual(clamp_origin(-129, 300, 256, 256, left, {"right"}), (-129, 300))
        self.assertEqual(clamp_origin(-128, 300, 256, 256, right, {"left"}), (-128, 300))
        self.assertEqual(clamp_origin(-1930, 300, 256, 256, left, {"right"}), (-1920, 300))
        self.assertEqual(clamp_origin(2500, 1400, 256, 256, right, {"left"}), (2304, 1144))
        above = (0, -1080, 1920, 0)
        self.assertEqual(clamp_origin(500, -129, 256, 256, above, {"bottom"}), (500, -129))
        self.assertEqual(clamp_origin(500, -128, 256, 256, right, {"top"}), (500, -128))

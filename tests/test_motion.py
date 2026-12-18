from motion import Track
import unittest


class FrameClockTests(unittest.TestCase):
    def test_irregular_durations_looping_and_one_shot(self):
        track = Track((None,) * 3, (42, 83, 125), 1, (0, 0))
        self.assertEqual([track.frame_at(t) for t in (0, 41, 42, 82, 83, 124, 125)],
                         [0, 0, 1, 1, 2, 2, 2])
        self.assertEqual(track.frame_at(125, loop=True), 0)
        self.assertEqual(track.frame_at(167, loop=True), 1)

import unittest

from transitions import Entry


class TransitionTests(unittest.TestCase):
    def test_holds_matched_pose_until_bridge_finishes(self):
        entry = Entry(14, -.01, .02, 67)
        for progress in (0, .015, .025):
            time, weight = entry.sample(progress, 2000, 233)
            self.assertEqual(time, 233)
            self.assertTrue(0 <= weight < 1)
        self.assertEqual(entry.sample(1, 2000, 233), (2000, 1))

    def test_frames_are_monotonic_after_blend(self):
        entry = Entry(0, 0, 0, 83)
        steps = [entry.sample(p, 550, 0)[0] for p in (0, .04, .2, .6, 1)]
        self.assertEqual(steps, sorted(steps))
        self.assertEqual(steps[-1], 550)

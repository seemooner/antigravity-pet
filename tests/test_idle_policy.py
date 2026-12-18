from unittest import TestCase
from idle_policy import IdlePolicy


class TestIdle(TestCase):
    tracks = {"blink", "ear_twitch", "gaze_left", "gaze_right"}

    def test_boundary_and_rotation(self):
        policy = IdlePolicy(lambda a, b: a)
        self.assertIsNone(policy.sample(4000, 4000, None, self.tracks))
        self.assertEqual(policy.sample(8003, 4000, None, self.tracks), "blink")
        policy.reset()
        self.assertEqual(policy.sample(8007, 4000, None, self.tracks), "ear_twitch")

    def test_no_backlog(self):
        policy = IdlePolicy(lambda a, b: a)
        self.assertIsNone(policy.sample(18600, 4000, None, self.tracks))
        self.assertIsNone(policy.sample(18601, 4000, None, self.tracks))
        policy.reset()
        self.assertIsNone(policy.sample(1, 4000, None, self.tracks))

    def test_gaze_uses_direction_and_available_tracks(self):
        policy = IdlePolicy(lambda a, b: b)
        self.assertEqual(policy.sample(16010, 4000, "left", self.tracks), "gaze_left")
        policy.reset()
        self.assertEqual(policy.sample(16010, 4000, "right", self.tracks), "gaze_right")
        self.assertIsNone(policy.sample(32010, 4000, "left", set()))

    def test_activity_levels_adjust_cadence_and_variety(self):
        full_tracks = {"blink", "ear_twitch", "stretch", "yawn", "gaze_left", "gaze_right"}
        quiet = IdlePolicy(lambda a, b: a, activity="quiet")
        self.assertEqual(quiet.due, 5)
        self.assertIsNone(quiet.sample(16005, 4000, None, full_tracks))
        self.assertEqual(quiet.sample(20005, 4000, None, full_tracks), "blink")

        lively = IdlePolicy(lambda a, b: b, activity="lively")
        self.assertEqual(lively.due, 2)
        self.assertEqual(lively.sample(8005, 4000, "right", full_tracks), "gaze_right")

        lively.set_activity("standard")
        self.assertEqual(lively.activity, "standard")
        self.assertEqual(lively.due, 4)

        with self.assertRaises(ValueError):
            IdlePolicy(activity="invalid")

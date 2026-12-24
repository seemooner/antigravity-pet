from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pet_behavior import Attention, Gaze, Mood, tap_region, tap_track
from pet_preferences import Preferences
from dataclasses import replace


class BehaviorTests(unittest.TestCase):
    def test_reverse_passes_through_neutral_and_times_out(self):
        gaze = Gaze(0, 0, 0)
        steps = [gaze.advance(t, -210 if t < 400 else 210, 0, 256)
                 for t in range(0, 1130, 16)]
        self.assertLess(min(steps), -.9)
        self.assertGreater(steps[-1], .9)
        self.assertLess(max(abs(a-b) for a, b in zip(steps, steps[1:])), .065)
        self.assertTrue(any(abs(x) < .04 for x in steps[25:]))
        for t in range(1140, 2000, 20):
            if gaze.advance(t, 210, 0, 256) is None:
                break
        else:
            self.fail("stationary gaze never rested")

    def test_motion_adjusts_regions(self):
        self.assertEqual(tap_region(164, 139, 320, 320), "body")
        self.assertEqual(tap_region(164, 139, 320, 320, "pat", .5), "head")
        self.assertEqual(tap_region(62, 139, 320, 320, "tail_glance", .5), "tail")
        self.assertNotEqual(tap_region(62, 139, 320, 320), "tail")

    def test_expressive_actions_are_limited(self):
        now = 0
        tracks = {"wave", "blink", "ear_twitch", "yawn"}
        mood = Mood(lambda: now)
        for track, accent in (("pat", "ear_twitch"), ("happy", "wave"), ("shy", "blink")):
            mood.respond("tap", track)
            now += 4500
            self.assertEqual(mood.idle_action("standard", tracks), accent)
            self.assertIsNone(mood.idle_action("standard", tracks))
            mood.respond("chat")
            self.assertIsNone(mood.idle_action("standard", tracks))
            now += 25000
        mood.respond("chat")
        self.assertIsNone(mood.idle_action("quiet", tracks))
        self.assertIsNone(mood.idle_action("standard", tracks))
        now += 900000
        self.assertEqual(mood.idle_action("standard", tracks), "yawn")
        self.assertIsNone(mood.idle_action("standard", tracks))

    def test_scaled_zones_and_bounds(self):
        for size in (256, 320):
            for x, y, zone in ((125, 50, "ears"), (207, 46, "ears"), (170, 99, "head"),
                               (155, 155, "body"), (73, 173, "tail"), (0, 0, None)):
                self.assertEqual(tap_region(x*size/320, y*size/320, size, size), zone)
        self.assertIsNone(tap_region(0, 0, 0, 0))

    def test_track_priority(self):
        tracks = {"shy", "pat", "ear_twitch", "tail_glance", "happy"}
        self.assertEqual(tap_track("ears", "shy", tracks), "shy")
        self.assertEqual(tap_track("ears", "pat", {"pat"}), "pat")
        self.assertEqual(tap_track("tail", "happy", tracks), "tail_glance")
        self.assertEqual(tap_track(None, "pat", tracks), "pat")

    def test_pointer_hysteresis_and_hold(self):
        a = Attention()
        def see(ms, x, y=0):
            return a.sample(ms, x, y, 256, "standard")
        self.assertIsNone(see(0, -130))
        self.assertIsNone(see(110, -130))
        self.assertEqual(see(190, -130), "gaze_left")
        self.assertIsNone(see(2000, -130))
        self.assertIsNone(see(2010, 50))
        self.assertIsNone(see(2100, -120))
        self.assertIsNone(see(2400, -120))
        self.assertIsNone(see(2500, 130))
        self.assertEqual(see(2700, 130), "gaze_right")
        self.assertIsNone(see(2710, -130))
        self.assertIsNone(see(2950, -130))
        self.assertIsNone(see(5000, 500))
        self.assertIsNone(see(5500, 110, 270))

    def test_mood_priorities_and_expiry(self):
        now = 0
        mood = Mood(lambda: now)
        self.assertEqual(mood.read(), "calm")
        mood.respond("gaze")
        self.assertEqual(mood.read(), "curious")
        for kind, track, expected in (("tap", "pat", "fond"), ("tap", "shy", "shy"),
                                      ("chat", None, "happy"), ("quota", None, "focused"),
                                      ("lift", None, "surprised")):
            mood.respond(kind, track)
            mood.respond("gaze")
            self.assertEqual(mood.read(), expected)
        now = 3000
        self.assertEqual(mood.read(), "calm")
        now = 900000
        self.assertEqual(mood.read(), "sleepy")
        mood.reset()
        self.assertEqual(mood.read(), "calm")

    def test_cursor_preference_roundtrip(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"prefs.ini"
            prefs = Preferences(path)
            self.assertTrue(prefs.options.follow_cursor)
            self.assertTrue(prefs.save(replace(prefs.options, follow_cursor=False)))
            self.assertFalse(Preferences(path).options.follow_cursor)

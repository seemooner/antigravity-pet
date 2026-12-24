import unittest
from idle_policy import IdlePolicy

from pet_behavior import Mood, chat_reaction, tap_region


class NewActions(unittest.TestCase):
    def test_all_day_idle_cadence(self):
        from random import Random
        tracks = self.tracks | {"blink", "ear_twitch", "stretch", "stretch_rub"}
        for mode in ("standard", "lively", "quiet"):
            now = 0
            mood = Mood(lambda: now)
            policy = IdlePolicy(Random(16).randint, mode)
            last = {}
            for now in range(4000, 86_400_001, 4000):
                track = mood.sample_idle(policy, now, 4000, tracks)
                if track in ("yawn", "stretch_rub", "desk", "drink"):
                    if track in last:
                        self.assertGreaterEqual(now - last[track], 360000 if track == "drink" else 300000)
                    last[track] = now
                self.assertNotIn(track, ("stretch", "rub"))
            self.assertEqual(set(last), set() if mode == "quiet" else {"stretch_rub", "drink", "desk", "yawn"})
            self.assertEqual(mood.last_contact, 0)

    def test_negative_requests_do_not_play_refused_actions(self):
        tracks = {"stretch_rub", "drink", "wave_both", "desk"}
        for text in ("别揉眼睛", "先不要伸个懒腰", "不想喝水", "不用喝饮料", "我并不困了"):
            with self.subTest(text=text):
                self.assertEqual(chat_reaction(text, tracks), (None, "happy"))
        self.assertEqual(chat_reaction("不想喝水，揉揉眼睛吧", tracks)[1], "stretch_rub")
        self.assertEqual(chat_reaction("不要揉眼睛，喝一口吧", tracks)[1], "drink")
        self.assertEqual(chat_reaction("我好困，别喝水", tracks)[1], "stretch_rub")
        self.assertEqual(chat_reaction("要不要喝水？", tracks)[1], "drink")
        self.assertEqual(chat_reaction("想不想伸个懒腰", tracks)[1], "stretch_rub")

    def test_lively_yawns_respect_mood_and_sleep_rotation(self):
        now = 0
        mood = Mood(lambda: now)
        policy = IdlePolicy(max, "lively")
        tracks = {"blink", "yawn"}

        def sample():
            return mood.sample_idle(policy, policy.due * 4000, 4000, tracks)

        self.assertEqual(sample(), "yawn")
        self.assertEqual(sample(), "blink")
        now = 299999
        self.assertIsNone(sample())
        now = 300000
        self.assertEqual(sample(), "yawn")
        now = 890000
        self.assertEqual(sample(), "blink")
        self.assertEqual(sample(), "yawn")
        self.assertEqual(mood.last_contact, 0)
        now = 900000
        self.assertEqual(sample(), "blink")
        now = 1190000
        self.assertEqual(sample(), "yawn")
        self.assertIsNone(sample())
        now += 300000
        mood.respond("quota")
        policy = IdlePolicy(max, "lively")
        self.assertEqual(sample(), "blink")

    def test_manual_yawn_and_quiet_mode(self):
        now = 0
        mood = Mood(lambda: now)
        policy = IdlePolicy(max, "quiet")
        mood.respond("manual", "yawn")
        for now in (15000, 299999, 300000):
            self.assertIsNone(mood.sample_idle(policy, policy.due * 4000, 4000, {"yawn"}))
        policy.set_activity("lively")
        self.assertEqual(mood.sample_idle(policy, 8000, 4000, {"yawn"}), "yawn")

    def test_cooling_stretch_leaves_short_actions_available(self):
        mood = Mood(lambda: 0)
        policy = IdlePolicy(max, "standard")
        mood.respond("manual", "stretch_rub")
        self.assertEqual(mood.sample_idle(policy, 16000, 4000, {"stretch_rub", "blink"}), "blink")
        self.assertEqual(policy.last, "blink")

    def test_combined_action_and_fallback(self):
        tracks = {"stretch_rub", "desk", "yawn"}
        for text in ("伸个懒腰", "揉揉眼睛", "我困了"):
            self.assertEqual(chat_reaction(text, tracks), ("stretch", "stretch_rub"))
        self.assertEqual(chat_reaction("伸懒腰", {"stretch"})[1], "stretch")
        self.assertEqual(chat_reaction("晚安", tracks)[1], "desk")
        for mode in ("standard", "lively", "quiet"):
            idle = IdlePolicy(min, mode)
            self.assertEqual(idle.sample(4000*idle.due, 4000, None, {"stretch_rub"}),
                             None if mode == "quiet" else "stretch_rub")

    def test_combined_cooldown_across_sleep_boundary(self):
        now = 0
        mood = Mood(lambda: now)
        now = 890000
        self.assertTrue(mood.try_stretch())
        self.assertEqual(mood.last_contact, 0)
        self.assertEqual(mood.read(), "sleepy")
        now = 899000
        self.assertFalse(mood.try_stretch())
        now = 900000
        tracks = {"stretch_rub", "desk", "yawn"}
        self.assertEqual(mood.idle_action("standard", tracks), "desk")
        mood.reset()
        now += 900000
        self.assertEqual(mood.idle_action("standard", tracks), "stretch_rub")
        self.assertIsNone(mood.idle_action("standard", tracks))
        self.assertEqual(mood.respond("manual", "stretch_rub"), "sleepy")

    tracks = {"drink", "desk", "rub", "wave_both", "wave", "yawn"}

    def test_cadence_and_quiet(self):
        now = 0
        mood = Mood(lambda: now)
        for now, expected in [(359999, None), (360000, "drink"), (360001, None),
                              (900000, "rub"), (900001, None), (1200000, "desk"),
                              (1500000, "yawn")]:
            self.assertIsNone(mood.idle_action("quiet", self.tracks))
            self.assertEqual(mood.idle_action("standard", self.tracks), expected)

    def test_chat_fallback_and_no_repeat(self):
        for text, track, old, state in (("早安", "wave_both", "wave", "happy"),
                                        ("我困了", "rub", "yawn", "sleepy"),
                                        ("晚安", "desk", "yawn", "sleepy"),
                                        ("一起喝水", "drink", "pat", "fond")):
            mood = Mood(lambda: 0)
            self.assertEqual(chat_reaction(text, self.tracks)[1], track)
            self.assertEqual(chat_reaction(text)[1], old)
            self.assertEqual(mood.respond("chat", track), state)
            self.assertIsNone(mood.idle_action("standard", self.tracks))

    def test_happy_follow_up_and_desk_pose(self):
        mood = Mood(lambda: 0)
        mood.respond("tap", "happy")
        self.assertEqual(mood.idle_action("standard", self.tracks), "wave_both")
        self.assertEqual(tap_region(175, 160, 320, 320, "desk", .5), "head")
        self.assertEqual(tap_region(175, 160, 320, 320, "desk", 0), "body")

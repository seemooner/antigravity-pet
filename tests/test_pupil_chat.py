import unittest

from pet_behavior import Mood, chat_reaction
from pupil_follow import Pupils, centres


class PupilChatTests(unittest.TestCase):
    def test_each_eye_aims_from_its_own_centre(self):
        eyes = centres("idle", 0)
        pupils = Pupils()
        for t in range(0, 360, 16):
            pupils.advance(t, eyes, (180, 98))
        red, gold = pupils.offsets
        self.assertTrue(red[0] > 0 > gold[0])
        self.assertTrue(red[1] < 0 < gold[1])
        self.assertFalse(centres("blink", .5))

    def test_return_and_bounds(self):
        eyes = centres("gaze_left", .43)
        pupils = Pupils()
        for t in range(0, 2400, 20):
            pupils.advance(t, eyes, (160, -900))
            for x,y in pupils.offsets:
                self.assertLessEqual(abs(x), 1.7)
                self.assertLessEqual(abs(y), 1.45)
                if t == 500:
                    self.assertLess(y, -1.4)
        self.assertTrue(all(abs(y) < .01 for x,y in pupils.offsets))

    def test_chat_mood_and_priority(self):
        for text, cue, mood in [
            ("我今天不开心，怎么办？", "comfort", "fond"),
            ("晚安啦，明天见", "night", "sleepy"),
            ("你好可爱呀", "praise", "shy"),
            ("考试通过了！", "cheer", "happy"),
            ("请问这是什么", "question", "curious"),
            ("我回来了", "hello", "happy"),
            ("我已经不难过了", None, "happy"),
            ("我不喜欢你这样说", None, "happy"),
        ]:
            actual, track = chat_reaction(text)
            self.assertEqual(actual, cue, text)
            self.assertEqual(Mood(lambda: 0).respond("chat", track), mood)

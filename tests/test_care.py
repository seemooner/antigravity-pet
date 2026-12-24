from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from dataclasses import replace
from care import CarePlan, GREETINGS, LINES
from pet_preferences import DesktopOptions, Preferences


class CareTests(TestCase):
    def setUp(self):
        self.now = 0
        self.plan = CarePlan(lambda: self.now)
        self.opts = DesktopOptions(greetings=True, care_minutes=30)

    def step(self, hour=15, blocked=False, busy=False, day=20):
        self.now += 30
        return self.plan.poll(datetime(2026,12,day,hour), self.opts, blocked, busy)

    def test_slots_and_restart(self):
        for hour, slot in [(8,6),(13,11),(19,18),(22,22)]:
            self.plan.next_allowed = 0
            self.assertEqual(self.step(hour), GREETINGS[slot])
            self.plan.next_allowed = 0
            self.assertIsNone(self.step(hour))
        self.assertEqual(self.step(7, day=21), GREETINGS[6])

    def test_quiet_night_and_suspend(self):
        for h in (23,0,5):
            self.assertIsNone(self.step(h))
        self.plan.active = 1790
        self.now += 600
        self.assertIsNone(self.step())
        self.assertEqual(self.plan.active, 0)

    def test_busy_defers_and_alternates(self):
        for _ in range(60):
            self.assertIsNone(self.step(busy=True))
        self.assertEqual(self.step(), LINES["water"])
        for _ in range(59):
            self.assertIsNone(self.step())
        self.assertEqual(self.step(), LINES["move"])

    def test_short_pause_and_long_reset(self):
        self.plan.active = 1790
        self.step(blocked=True)
        self.assertEqual(self.plan.active, 1790)
        self.assertIsNone(self.step())
        self.assertIsNone(self.step())
        self.assertEqual(self.step(), LINES["water"])
        self.plan.active = 1500
        for _ in range(32):
            self.assertIsNone(self.step(blocked=True))
        self.assertEqual(self.plan.active, 0)

    def test_muted(self):
        self.plan.mute_until = 3600
        for _ in range(119):
            self.assertIsNone(self.step(7))
        self.assertEqual(self.step(7), GREETINGS[6])

    def test_settings(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"prefs.ini"
            prefs = Preferences(p)
            self.assertFalse(prefs.options.greetings)
            self.assertEqual(prefs.options.care_minutes, 0)
            self.assertTrue(prefs.save(self.opts))
            self.assertEqual(Preferences(p).options, self.opts)
            prefs.store.setValue("care/minutes", -1)
            prefs.store.sync()
            self.assertEqual(Preferences(p).options.care_minutes, 0)

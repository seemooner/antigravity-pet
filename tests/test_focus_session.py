import unittest
from focus_session import Countdown, FocusSession
from unittest.mock import Mock
from action_state import Phase


class CountdownTest(unittest.TestCase):
    def test_delayed_alarm_still_gives_full_break(self):
        self.timer.start("专注", 25, True)
        self.now += 1799
        self.assertEqual(self.timer.finish(), "专注")
        self.assertEqual(self.timer.remaining(), 300)

    def test_cancel_at_deadline_prevents_break(self):
        session = Mock(state=self.timer)
        session.advance.side_effect = self.timer.finish
        self.timer.start("专注", 25, True)
        self.now += 1500
        FocusSession.command(session, self.timer.cancel)
        self.assertIsNone(self.timer.kind)
        session.schedule.assert_called_once()

    def test_regular_bubble_does_not_block_reminder(self):
        pet = Mock(closing=False, dock=None, gesture=None, _quota_ui=None)
        pet.machine.update.return_value.phase = Phase.IDLE
        pet.pack.tracks = {"wave_both"}
        pet.personal.names.owner = ""
        pet.reaction_bubble.isVisible.return_value = True
        session = Mock(pet=pet)
        session.controls.fullscreen_controller.yielded = False
        for important in (False, True):
            pet.reaction_bubble.important = important
            FocusSession.notify(session, "休息")
        pet.start_interaction.assert_called_once_with("wave_both", manual=False)
        pet.reaction_bubble.present.assert_called_once()

    def setUp(self):
        self.now = 100
        self.timer = Countdown(lambda: self.now)

    def test_pause_keeps_fraction_and_does_not_restart(self):
        t = self.timer
        self.assertTrue(t.start("专注", 25))
        self.now += 67.5
        self.assertEqual(t.status(), "专注  23:53")
        t.toggle()
        self.now += 9000
        self.assertIsNone(t.finish())
        self.assertFalse(t.start("休息", 5))
        self.assertEqual(t.remaining(), 1432.5)
        t.toggle()
        self.now += 1432.49
        self.assertIsNone(t.finish())
        self.now += .02
        self.assertEqual(t.finish(), "专注")
        self.assertIsNone(t.finish())
        self.assertEqual(t.completed, 1)

    def test_no_catchup_and_no_points_for_break_or_cancel(self):
        t = self.timer
        t.start("专注", 45)
        t.cancel()
        self.now += 100000
        self.assertIsNone(t.finish())
        t.start("休息", 5)
        self.now += 100000
        self.assertEqual(t.finish(), "休息")
        self.assertEqual(t.completed, 0)
        self.assertIsNone(t.finish())
        self.assertIsNone(t.kind)

    def test_boundary_and_invalid_commands(self):
        t = self.timer
        self.assertFalse(t.start("专注", -1))
        self.assertFalse(t.start("计时", 15))
        t.toggle()
        self.assertIsNone(t.deadline)
        t.start("专注", 15)
        self.now += 900
        t.toggle()
        self.assertEqual(t.finish(), "专注")
        self.assertEqual(t.status(), "专注已结束")
        self.assertIsNone(t.deadline)

    def test_paired_session_break_has_its_own_clock(self):
        t = self.timer
        self.assertTrue(t.start("专注", 25, True))
        self.now += 100
        t.toggle()
        self.now += 600
        t.toggle()
        self.now += 1400
        self.assertEqual(t.finish(), "专注")
        self.assertEqual((t.kind, t.remaining(), t.completed, t.focus_minutes), ("休息", 300, 1, 25))
        self.assertIsNone(t.finish())
        self.now += 300
        self.assertEqual(t.finish(), "休息")
        self.assertIsNone(t.kind)
        self.assertEqual((t.completed, t.focus_minutes), (1, 25))

    def test_no_stale_break_after_cancel_or_sleep(self):
        t = self.timer
        self.assertFalse(t.start("休息", 25, True))
        self.assertFalse(t.start("专注", 5))
        t.start("专注", 25, True)
        t.cancel()
        t.start("专注", 15)
        self.now += 900
        self.assertEqual(t.finish(), "专注")
        self.assertIsNone(t.kind)
        t.start("专注", 25, True)
        self.now += 1801
        self.assertEqual(t.finish(), "专注")
        self.assertIsNone(t.kind)
        self.assertEqual(t.focus_minutes, 40)

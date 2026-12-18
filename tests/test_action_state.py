import unittest

from action_state import Action, ActionMachine, Phase


class Clock:
    def __init__(self):
        self.ms = 0

    def __call__(self):
        return self.ms

    def step(self, ms):
        self.ms += ms


class ActionMachineTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.pet = ActionMachine(clock=self.clock, drag_threshold=5,
                                 lift_ms=100, land_ms=120, interaction_ms=240)

    def test_tap_before_180ms_plays_interaction_once(self):
        first = self.pet.press((10, 10))
        self.clock.step(179)
        self.assertEqual(self.pet.update().phase, Phase.ARMED)
        self.assertTrue(self.pet.release(first))
        interaction = self.pet.update()
        self.assertEqual((interaction.action, interaction.phase, interaction.progress),
                         (Action.INTERACTION, Phase.PLAYING, 0))
        self.assertFalse(self.pet.release(first))
        self.clock.step(120)
        current = self.pet.update()
        self.assertEqual(current.animation_id, interaction.animation_id)
        self.assertEqual(current.progress, .5)
        self.clock.step(120)
        self.assertEqual(self.pet.update().action, Action.IDLE)

    def test_hold_starts_at_180ms_inclusive(self):
        self.pet.press((0, 0))
        self.clock.step(179)
        self.assertEqual(self.pet.update().action, Action.IDLE)
        self.clock.step(1)
        state = self.pet.update()
        self.assertEqual((state.action, state.phase, state.progress),
                         (Action.LIFT, Phase.LIFTING, 0))

    def test_feedback_uses_source_duration_without_changing_animation_id(self):
        token = self.pet.press((0, 0))
        self.assertTrue(self.pet.release(token))
        action_id = self.pet.update().animation_id
        self.assertTrue(self.pet.set_interaction_duration(action_id, 2000))
        self.clock.step(1000)
        state = self.pet.update()
        self.assertEqual((state.animation_id, state.progress), (action_id, .5))
        token = self.pet.press((0, 0))
        self.pet.move(token, (5, 0))
        self.assertFalse(self.pet.set_interaction_duration(action_id, 3000))
        self.assertEqual(self.pet.update().action, Action.LIFT)

    def test_release_exactly_at_hold_boundary_without_update_is_not_a_tap(self):
        token = self.pet.press((0, 0))
        self.clock.step(180)
        self.assertTrue(self.pet.release(token))
        state = self.pet.update()
        self.assertEqual(state.action, Action.LAND)
        self.assertEqual(state.land_from_lift_progress, 0)

    def test_drag_threshold_is_inclusive_and_measured_from_press(self):
        token = self.pet.press((10, 10))
        self.pet.move(token, (12, 14))
        self.assertEqual(self.pet.update().phase, Phase.ARMED)
        self.pet.move(token, (13, 14))
        self.assertEqual(self.pet.update().action, Action.LIFT)

    def test_short_drag_lands_from_current_lift_progress(self):
        token = self.pet.press((0, 0))
        self.clock.step(20)
        self.pet.move(token, (5, 0))
        self.clock.step(35)
        self.assertEqual(self.pet.update().progress, .35)
        self.pet.release(token)
        state = self.pet.update()
        self.assertEqual((state.phase, state.progress, state.land_from_lift_progress),
                         (Phase.LANDING, 0, .35))
        self.clock.step(60)
        state = self.pet.update()
        self.assertEqual((state.progress, state.land_from_lift_progress), (.5, .35))
        self.clock.step(60)
        self.assertEqual(self.pet.update().action, Action.IDLE)

    def test_normal_lift_hover_land_idle_sequence(self):
        token = self.pet.press((0, 0))
        self.pet.move(token, (5, 0))
        self.clock.step(99)
        self.assertEqual(self.pet.update().phase, Phase.LIFTING)
        self.clock.step(1)
        self.assertEqual(self.pet.update().phase, Phase.HOVERING)
        self.clock.step(1000)
        self.assertEqual(self.pet.update().action, Action.HOVER)
        self.pet.release(token)
        self.assertEqual(self.pet.update().land_from_lift_progress, 1)
        self.clock.step(119)
        self.assertEqual(self.pet.update().action, Action.LAND)
        self.clock.step(1)
        self.assertEqual(self.pet.update().phase, Phase.IDLE)

    def test_duplicate_press_and_release_do_not_rearm_existing_gesture(self):
        first = self.pet.press((0, 0))
        self.clock.step(150)
        self.assertIsNone(self.pet.press((100, 100)))
        self.clock.step(30)
        self.assertEqual(self.pet.update().action, Action.LIFT)
        self.assertTrue(self.pet.release(first))
        landing = self.pet.update()
        self.assertFalse(self.pet.release(first))
        self.assertEqual(self.pet.update(), landing)

    def test_star_dial_is_grabbed_immediately_and_never_resumes(self):
        star = self.pet.play_star_dial(900)
        self.clock.step(75)
        self.assertEqual(self.pet.update().action, Action.STAR_DIAL)
        token = self.pet.press((1, 1))
        self.assertEqual(self.pet.update().action, Action.LIFT)
        self.assertFalse(self.pet.finish_playback(star))
        self.clock.step(25)
        self.pet.release(token)
        self.clock.step(120)
        self.assertEqual(self.pet.update().action, Action.IDLE)
        self.clock.step(650)
        self.assertEqual(self.pet.update().action, Action.IDLE)

    def test_regrab_during_landing_ignores_old_input_and_old_end(self):
        first = self.pet.press((0, 0))
        self.pet.move(first, (5, 0))
        self.clock.step(20)
        self.pet.release(first)
        old_landing = self.pet.update().animation_id
        self.clock.step(90)
        second = self.pet.press((17, 13))
        self.assertNotEqual(first, second)
        self.assertEqual(self.pet.update().action, Action.LIFT)
        self.assertFalse(self.pet.release(first))
        self.assertFalse(self.pet.move(first, (50, 50)))
        self.clock.step(30)
        self.assertFalse(self.pet.finish_playback(old_landing))
        self.assertEqual(self.pet.update().progress, .3)
        self.pet.release(second)
        self.assertEqual(self.pet.update().land_from_lift_progress, .3)

    def test_old_playback_end_cannot_finish_a_new_playback(self):
        first = self.pet.play_star_dial(30)
        self.clock.step(30)
        second = self.pet.play_star_dial(90)
        self.assertNotEqual(second, first)
        self.assertFalse(self.pet.finish_playback(first))
        self.assertEqual(self.pet.update().animation_id, second)
        self.assertTrue(self.pet.finish_playback(second))
        self.assertEqual(self.pet.update().action, Action.IDLE)

    def test_late_timer_uses_hold_deadline_not_polling_time(self):
        self.pet.press((0, 0))
        self.clock.step(230)
        self.assertEqual(self.pet.update().progress, .5)
        self.clock.step(50)
        self.assertEqual(self.pet.update().action, Action.HOVER)

    def test_release_position_catches_coalesced_move_events(self):
        token = self.pet.press((0, 0))
        self.clock.step(40)
        self.pet.release(token, (0, 5))
        self.assertEqual(self.pet.update().action, Action.LAND)
        self.assertEqual(self.pet.update().land_from_lift_progress, 0)


if __name__ == "__main__":
    unittest.main()

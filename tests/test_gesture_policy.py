import unittest

from action_state import ActionMachine
from gesture_policy import GesturePolicy


TRACKS = {"idle", "pat", "happy", "tail_glance", "shy", "quota"}


class Clock:
    ms = 0

    def __call__(self):
        return self.ms


class GesturePolicyTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.pet = ActionMachine(clock=self.clock, drag_threshold=5)
        self.policy = GesturePolicy(clock=self.clock)

    def release(self, token, position=None):
        accepted = self.pet.release(token, position)
        self.policy.on_release(token, accepted=accepted, state=self.pet.update())

    def tap(self, ms, tracks=TRACKS):
        self.clock.ms = ms
        self.release(self.pet.press((0, 0)))
        return self.feedback(tracks)

    def feedback(self, tracks=TRACKS):
        return self.policy.take_feedback(self.pet.update(), tracks)

    def quota(self, *, manual=True, tracks=TRACKS):
        return self.policy.request_star_dial(self.pet.update(), tracks, manual=manual)

    def test_regular_feedback_rotates_and_each_request_is_taken_once(self):
        self.assertEqual(
            [self.tap(ms) for ms in (0, 4100, 8200, 12_300)],
            ["pat", "happy", "tail_glance", "pat"],
        )
        self.assertIsNone(self.feedback())

    def test_third_tap_at_exact_four_second_boundary_triggers_shy(self):
        self.assertEqual(self.tap(0), "pat")
        self.assertEqual(self.tap(2000), "happy")
        self.assertEqual(self.tap(4000), "shy")

    def test_expired_first_tap_is_excluded_but_second_still_counts(self):
        self.assertEqual(self.tap(0), "pat")
        self.assertEqual(self.tap(2500), "happy")
        self.assertEqual(self.tap(4001), "tail_glance")
        self.assertEqual(self.tap(4500), "shy")

    def test_combo_resets_count_without_advancing_regular_rotation(self):
        self.assertEqual(
            [self.tap(ms) for ms in (0, 1, 2, 3, 4, 5, 6)],
            ["pat", "happy", "shy", "tail_glance", "pat", "shy", "happy"],
        )

    def test_window_is_measured_from_successful_release(self):
        first = self.pet.press((0, 0))
        self.clock.ms = 179
        self.release(first)
        self.assertEqual(self.feedback(), "pat")
        self.assertEqual(self.tap(2050), "happy")
        self.assertEqual(self.tap(4179), "shy")

    def test_repeated_release_even_reported_as_accepted_does_not_count_twice(self):
        first = self.pet.press((0, 0))
        self.release(first)
        self.policy.on_release(first, accepted=True, state=self.pet.update())
        self.assertEqual(self.feedback(), "pat")
        self.policy.on_release(first, accepted=True, state=self.pet.update())
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(100), "happy")
        self.policy.on_release(first, accepted=True, state=self.pet.update())
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(200), "shy")
        self.policy.on_release(first, accepted=True, state=self.pet.update())
        self.assertIsNone(self.feedback())

    def test_rejected_release_does_not_borrow_another_taps_state(self):
        self.assertEqual(self.tap(0), "pat")
        stale = self.pet.press((0, 0))
        self.release(stale)
        self.assertEqual(self.feedback(), "happy")
        self.release(stale + 1)  # No such active press; existing state is still PLAYING.
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(100), "shy")

    def test_hold_at_180_ms_does_not_count(self):
        self.assertEqual(self.tap(0), "pat")
        held = self.pet.press((0, 0))
        self.clock.ms = 180
        self.release(held)
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(400), "happy")
        self.assertEqual(self.tap(500), "shy")

    def test_drag_only_visible_at_release_threshold_does_not_count(self):
        self.assertEqual(self.tap(0), "pat")
        held = self.pet.press((0, 0))
        self.release(held, (3, 4))
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(200), "happy")
        self.assertEqual(self.tap(300), "shy")

    def test_quick_regrab_during_landing_does_not_count(self):
        self.assertEqual(self.tap(0), "pat")
        first = self.pet.press((0, 0))
        self.pet.move(first, (10, 0))
        self.release(first)
        self.release(self.pet.press((0, 0)))
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(200), "happy")
        self.assertEqual(self.tap(300), "shy")

    def test_drag_can_cancel_pending_feedback_before_it_is_taken(self):
        self.release(self.pet.press((0, 0)))
        stale_snapshot = self.pet.update()
        drag = self.pet.press((0, 0))
        self.pet.move(drag, (6, 0))
        self.policy.cancel_feedback()
        self.assertIsNone(self.policy.take_feedback(stale_snapshot, TRACKS))
        self.release(drag)
        self.assertEqual(self.tap(200), "happy")

    def test_new_render_state_drops_pending_feedback_from_old_playback(self):
        self.assertEqual(self.tap(0), "pat")
        self.clock.ms = 100
        self.release(self.pet.press((0, 0)))
        stale_snapshot = self.pet.update()
        self.clock.ms = 450
        self.assertIsNone(self.feedback())
        self.assertIsNone(self.policy.take_feedback(stale_snapshot, TRACKS))

    def test_old_snapshot_does_not_discard_new_pending_request(self):
        self.assertEqual(self.tap(0), "pat")
        older = self.pet.update()
        self.clock.ms = 100
        self.release(self.pet.press((0, 0)))
        self.assertIsNone(self.policy.take_feedback(older, TRACKS))
        self.assertEqual(self.feedback(), "happy")

    def test_latest_confirmed_tap_replaces_unconsumed_feedback(self):
        self.release(self.pet.press((0, 0)))
        self.clock.ms = 100
        self.release(self.pet.press((0, 0)))
        self.assertEqual(self.feedback(), "happy")
        self.assertIsNone(self.feedback())
        self.assertEqual(self.tap(200), "shy")

    def test_manual_star_dial_only_from_idle(self):
        quota_request = self.quota()
        self.assertEqual(quota_request, "quota")
        self.assertIsNotNone(self.pet.play_star_dial(5200))
        self.assertIsNone(self.quota())  # quota playing
        held = self.pet.press((0, 0))  # grabbing quota playback starts lift
        self.assertIsNone(self.quota())  # lifting
        self.clock.ms = 150
        self.assertIsNone(self.quota())  # hovering
        self.release(held)
        self.assertIsNone(self.quota())  # landing
        self.clock.ms = 330
        self.assertEqual(self.quota(), "quota")
        armed = self.pet.press((0, 0))
        self.assertIsNone(self.quota())  # armed still uses Action.IDLE
        self.release(armed)
        self.assertIsNone(self.quota())  # regular interaction playing
        self.clock.ms = 680
        self.assertEqual(self.quota(), "quota")

    def test_background_query_never_requests_or_queues_star_dial(self):
        self.assertIsNone(self.quota(manual=False))
        self.release(self.pet.press((0, 0)))
        self.assertIsNone(self.quota(manual=False))
        self.assertEqual(self.feedback(), "pat")
        self.clock.ms = 350
        self.assertIsNone(self.feedback())
        self.assertIsNone(self.quota(manual=False, tracks=set()))
        self.assertEqual(self.quota(), "quota")

    def test_missing_regular_animation_returns_idle_not_another_action(self):
        self.assertEqual(self.tap(0, {"idle", "happy", "shy"}), "idle")
        self.assertEqual(self.tap(100), "happy")

    def test_missing_shy_returns_idle_and_still_resets_the_combo(self):
        self.assertEqual(self.tap(0), "pat")
        self.assertEqual(self.tap(100), "happy")
        self.assertEqual(self.tap(200, set()), "idle")
        self.assertEqual(self.tap(300), "tail_glance")
        self.assertEqual(self.tap(400), "pat")

    def test_missing_quota_track_returns_idle_only_for_manual_idle_request(self):
        self.assertEqual(self.quota(tracks=set()), "idle")
        self.assertIsNone(self.quota(manual=False, tracks=set()))
        self.pet.press((0, 0))
        self.assertIsNone(self.quota(tracks=set()))


if __name__ == "__main__":
    unittest.main()

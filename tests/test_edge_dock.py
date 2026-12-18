import unittest

from edge_dock import DockPhase, EdgeDockPolicy, PlaybackIntent


TRACKS = {
    "idle",
    "edge_enter_left", "edge_peek_left",
    "edge_enter_right", "edge_peek_right",
}


class Clock:
    now = 0

    def __call__(self):
        return self.now


class Waits:
    def __init__(self, *values):
        self.values = iter(values)
        self.bounds = []

    def __call__(self, low, high):
        self.bounds.append((low, high))
        return next(self.values, 8_000)


class EdgeDockTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.waits = Waits(8_000, 18_000)
        self.policy = EdgeDockPolicy(TRACKS, clock=self.clock, randint=self.waits)

    def settle(self, side="left"):
        enter = self.policy.dock(side)
        return self.policy.playback_finished(enter.sequence)

    def test_both_sides_use_their_own_tracks_and_explicit_segment_intents(self):
        for side in ("left", "right"):
            with self.subTest(side=side):
                enter = self.policy.dock(side)
                self.assertEqual(enter.side, side)
                self.assertEqual(enter.track, f"edge_enter_{side}")
                self.assertEqual(enter.phase, DockPhase.ENTER)
                self.assertEqual(enter.intent, PlaybackIntent.PLAY_ENTER)
                wait = self.policy.playback_finished(enter.sequence)
                self.assertEqual(wait.track, f"edge_enter_{side}")
                self.assertEqual(wait.intent, PlaybackIntent.HOLD_DOCKED)
                peek = self.policy.request_peek()
                self.assertEqual(peek.track, f"edge_peek_{side}")
                self.assertEqual(peek.intent, PlaybackIntent.PEEK_OUT)
                retract = self.policy.playback_finished(peek.sequence)
                self.assertEqual(retract.track, peek.track)
                self.assertEqual(retract.intent, PlaybackIntent.RETRACT)
                self.assertEqual(self.policy.playback_finished(retract.sequence).phase, DockPhase.WAIT)

    def test_random_minimum_is_measured_from_enter_completion(self):
        enter = self.policy.dock("left")
        self.clock.now = 400
        self.policy.playback_finished(enter.sequence)
        self.assertEqual(self.waits.bounds, [(8_000, 18_000)])
        self.assertEqual(self.policy.due_at_ms, 8_400)
        self.clock.now = 8_399
        self.assertIsNone(self.policy.update())
        self.clock.now = 8_400
        self.assertEqual(self.policy.update().phase, DockPhase.PEEK)
        self.assertIsNone(self.policy.update())

    def test_random_maximum_fresh_deadline_starts_after_retract(self):
        self.settle()
        self.clock.now = 8_000
        peek = self.policy.update()
        self.clock.now = 8_700
        retract = self.policy.playback_finished(peek.sequence)
        self.clock.now = 9_200
        self.policy.playback_finished(retract.sequence)
        self.assertEqual(self.policy.due_at_ms, 27_200)
        self.assertEqual(self.waits.bounds, [(8_000, 18_000)] * 2)
        self.clock.now = 27_199
        self.assertIsNone(self.policy.update())
        self.clock.now = 27_200
        self.assertEqual(self.policy.update().phase, DockPhase.PEEK)

    def test_manual_peek_is_immediate_only_from_waiting(self):
        enter = self.policy.dock("right")
        self.assertIsNone(self.policy.request_peek())
        self.assertIsNone(self.policy.update())
        self.policy.playback_finished(enter.sequence)
        self.clock.now = 901
        manual = self.policy.request_peek()
        self.assertEqual(manual.phase, DockPhase.PEEK)
        self.assertIsNone(self.policy.due_at_ms)
        self.assertIsNone(self.policy.request_peek())
        retract = self.policy.playback_finished(manual.sequence)
        self.assertEqual(retract.phase, DockPhase.RETRACT)
        self.assertIsNone(self.policy.request_peek())

    def test_timer_does_not_accumulate_while_animation_is_running(self):
        self.settle()
        peek = self.policy.request_peek()
        self.clock.now = 100_000
        self.assertIsNone(self.policy.update())
        retract = self.policy.playback_finished(peek.sequence)
        self.clock.now = 150_000
        self.assertIsNone(self.policy.update())
        self.policy.playback_finished(retract.sequence)
        self.assertEqual(self.policy.due_at_ms, 168_000)
        self.assertIsNone(self.policy.update())

    def test_quota_hover_and_click_keep_all_three_docked_poses(self):
        requested = self.settle()
        for phase in (DockPhase.WAIT, DockPhase.PEEK, DockPhase.RETRACT):
            with self.subTest(phase=phase):
                self.assertEqual(requested.phase, phase)
                self.policy.set_quota_active(True)
                self.assertTrue(self.policy.quota_click())
                self.clock.now += 100_000
                self.assertIsNone(self.policy.update())
                self.assertEqual(self.policy.current, requested)
                self.assertEqual(self.policy.side, "left")
                self.policy.set_quota_active(False)
                if phase == DockPhase.WAIT:
                    requested = self.policy.request_peek()
                elif phase == DockPhase.PEEK:
                    requested = self.policy.playback_finished(requested.sequence)
        self.assertIsNone(self.policy.due_at_ms)

    def test_quota_time_does_not_stockpile_random_peeks(self):
        self.settle()
        self.clock.now = 5_000
        self.assertTrue(self.policy.quota_click())
        self.assertIsNone(self.policy.due_at_ms)
        self.clock.now = 30_000
        self.assertIsNone(self.policy.update())
        self.policy.set_quota_active(False)
        self.assertEqual(self.policy.due_at_ms, 48_000)
        self.policy.set_quota_active(False)
        self.assertEqual(self.policy.due_at_ms, 48_000)
        self.assertIsNone(self.policy.update())
        self.clock.now = 48_000
        self.assertEqual(self.policy.update().phase, DockPhase.PEEK)

    def test_finishing_retract_while_quota_is_active_does_not_arm(self):
        self.settle()
        peek = self.policy.request_peek()
        retract = self.policy.playback_finished(peek.sequence)
        self.policy.set_quota_active(True)
        settled = self.policy.playback_finished(retract.sequence)
        self.assertEqual(settled.phase, DockPhase.WAIT)
        self.assertEqual(self.waits.bounds, [(8_000, 18_000)])
        self.assertIsNone(self.policy.due_at_ms)
        self.clock.now = 25_000
        self.assertIsNone(self.policy.update())
        self.policy.set_quota_active(False)
        self.assertEqual(self.policy.due_at_ms, 43_000)

    def test_drag_cancels_pending_timer_and_stale_animation_completion(self):
        wait = self.settle()
        idle = self.policy.start_drag()
        self.assertEqual(idle.phase, DockPhase.IDLE)
        self.assertEqual(idle.track, "idle")
        self.assertGreater(idle.sequence, wait.sequence)
        self.assertFalse(self.policy.quota_click())
        self.clock.now = 55_000
        self.assertIsNone(self.policy.update())
        self.assertIsNone(self.policy.playback_finished(wait.sequence))
        self.settle()
        peek = self.policy.request_peek()
        self.policy.start_drag()
        self.assertIsNone(self.policy.playback_finished(peek.sequence))
        self.assertIsNone(self.policy.due_at_ms)

    def test_edge_change_and_geometry_change_invalidate_inflight_requests(self):
        left = self.policy.dock("left")
        right = self.policy.dock("right")
        self.assertGreater(right.sequence, left.sequence)
        self.assertIsNone(self.policy.playback_finished(left.sequence))
        self.assertEqual(self.policy.current, right)
        wait = self.policy.playback_finished(right.sequence)
        self.assertIsNone(self.policy.playback_finished(right.sequence))
        peek = self.policy.request_peek()
        retract = self.policy.playback_finished(peek.sequence)
        self.assertGreater(retract.sequence, wait.sequence)
        self.policy.geometry_changed()
        self.assertIsNone(self.policy.playback_finished(retract.sequence))
        self.assertEqual(self.policy.phase, DockPhase.IDLE)

    def test_missing_requested_side_never_borrows_other_sides_clip(self):
        self.policy.set_available_tracks({"idle", "edge_enter_left", "edge_peek_right"})
        for side in ("left", "right"):
            with self.subTest(side=side):
                request = self.policy.dock(side)
                self.assertIsNone(request.side)
                self.assertEqual(request.track, "idle")
                self.assertIsNone(self.policy.due_at_ms)
        self.assertEqual(self.waits.bounds, [])

    def test_asset_change_retires_queued_and_in_flight_playback(self):
        self.settle("right")
        peek = self.policy.request_peek()
        fallback = self.policy.set_available_tracks(TRACKS - {"edge_peek_right"})
        self.assertEqual(fallback.phase, DockPhase.IDLE)
        self.assertIsNone(self.policy.playback_finished(peek.sequence))
        self.assertIsNone(self.policy.update())
        self.assertEqual(self.settle("left").phase, DockPhase.WAIT)

    def test_repeat_cancel_does_not_create_another_idle_request(self):
        self.policy.dock("left")
        first = self.policy.cancel()
        self.assertIsNone(self.policy.cancel())
        self.assertEqual(self.policy.current, first)


if __name__ == "__main__":
    unittest.main()

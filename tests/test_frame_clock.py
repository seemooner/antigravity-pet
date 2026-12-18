import unittest

from action_state import ActionMachine, HOLD_MS
from frame_clock import next_delay


class FrameClockTests(unittest.TestCase):
    def test_source_timestamps_and_loop_wrap(self):
        for ends in ((42, 83, 125), (33, 67, 100), (17, 33, 50)):
            for index, end in enumerate(ends):
                begin = ends[index - 1] if index else 0
                for epoch in (0, 3 * ends[-1]):
                    self.assertEqual(next_delay(ends, index, epoch + begin, loop=True), end - begin)
                    self.assertEqual(next_delay(ends, index, epoch + end - .4, loop=True), 1)

    def test_partial_landing_and_pose_entry(self):
        ends = (25, 50, 75, 100)
        self.assertEqual(next_delay(ends, 2, 50, start=50), 50)
        self.assertEqual(next_delay(ends, 2, 50, start=50, blend_ms=20), 40)
        self.assertEqual(next_delay(ends, 3, 101), 1)

    def test_long_press_deadline_precedes_dock_wakeup(self):
        now = 1000
        machine = ActionMachine(drag_threshold=3, clock=lambda: now, lift_ms=550)
        self.assertIsNone(machine.deadline_ms)
        machine.press((5, 5))
        self.assertEqual(machine.deadline_ms, now + HOLD_MS)
        now += HOLD_MS
        machine.update()
        self.assertEqual(machine.deadline_ms, now + 550)
        now += 550
        machine.update()
        self.assertIsNone(machine.deadline_ms)

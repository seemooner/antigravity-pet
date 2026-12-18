import unittest
from drag_position import shared_sides, physical_point


class MixedDpiTests(unittest.TestCase):
    left = (0, 0, 1680, 1120, 1.5)
    right = (2520, 0, 2048, 1152, 1.25)

    def test_seam_both_directions(self):
        screens = [self.left, self.right]
        self.assertEqual(shared_sides(self.left, screens, (1677, 410)), {"right"})
        self.assertEqual(shared_sides(self.right, screens, (2524, 490)), {"left"})
        self.assertEqual(physical_point(self.right, (2396, 360)), (2365, 450))

    def test_exposed_end_of_longer_screen(self):
        self.assertEqual(shared_sides(self.left, [self.left, self.right], (1679, 1000)), set())

    def test_negative_origin_and_vertical_stack(self):
        upper = (-400, -1440, 2048, 1152, 1.25)
        self.assertEqual(shared_sides(upper, [upper, self.left], (100, -289)), {"bottom"})
        self.assertEqual(shared_sides(self.left, [upper, self.left], (200, 2)), {"top"})
        self.assertEqual(shared_sides(self.left, [self.left], (0, 0)), set())

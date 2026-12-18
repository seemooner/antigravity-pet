import unittest

from lz4 import block
from PIL import Image
from tools.measure_media import frame_data


class FrameDataTests(unittest.TestCase):
    def test_empty_frame_preserves_transparent_canvas(self):
        frame = Image.new("RGBA", (4, 4), (200, 40, 10, 0))
        self.assertEqual(frame_data(frame, 4), ((0, 0, 0, 0), b""))

    def test_bbox_and_premultiplication_round_trip(self):
        frame = Image.new("RGBA", (4, 4))
        frame.putpixel((2, 1), (200, 100, 40, 128))
        bounds, payload = frame_data(frame, 4)
        self.assertEqual(bounds, (2, 1, 1, 1))
        self.assertEqual(payload, bytes((100, 50, 20, 128)))
        self.assertEqual(block.decompress(block.compress(payload)), payload)


if __name__ == "__main__":
    unittest.main()

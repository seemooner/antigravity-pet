import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
import wardrobe_trial as w


class TrialClose(unittest.TestCase):
    def test_close_during_wait(self):
        for stop in (800, 1300, 8000):
            pet = MagicMock(closing=False, presented=("wave_both",))
            def wait(ms):
                if ms == stop:
                    pet.closing = True
            with TemporaryDirectory() as folder, patch.object(w, "QApplication"), patch.object(w, "wear", return_value=True), patch.object(w, "wait", wait):
                self.assertEqual(w.run(pet, Path(folder)/"run", seconds=3600), 1)
                pet.close.assert_not_called()

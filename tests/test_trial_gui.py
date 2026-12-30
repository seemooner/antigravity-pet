import sys
import unittest
from unittest.mock import patch

import wardrobe_trial as trial


class GuiTests(unittest.TestCase):
    def test_windows(self):
        rows = [{"gdi": n} for n in range(60)]
        result = trial.gui_summary(rows, "gdi")
        self.assertEqual(result, dict(valid=60, missing=0, peak=59, first30=14.5,
                                      last30=44.5, window_overlap=False))
        rows[20]["gdi"] = None
        short = trial.gui_summary(rows, "gdi")
        self.assertTrue(short["window_overlap"])
        self.assertEqual((short["valid"], short["missing"]), (59, 1))

    def test_empty(self):
        for rows in ([], [{"user": None}]):
            self.assertEqual(trial.gui_summary(rows, "user"),
                             dict(valid=0, missing=len(rows), peak=None, first30=None,
                                  last30=None, window_overlap=True))

    @unittest.skipUnless(sys.platform == "win32", "Windows handles")
    def test_sampling(self):
        with patch.object(trial, "_GUI_RESOURCES_API", None), patch.object(trial.c, "WinDLL") as dll:
            api = dll.return_value.GetGuiResources
            api.return_value = 0
            trial.c.set_last_error(5)
            self.assertEqual(trial.gui_resource(None, 0), 0)
            api.side_effect = lambda *_: trial.c.set_last_error(5) or 0
            self.assertIsNone(trial.gui_resource(None, 1))
            api.side_effect = [13, 17]
            sample = trial.memory()
            self.assertEqual((sample["gdi"], sample["user"]), (13, 17))
            dll.assert_called_once_with("user32", use_last_error=True)

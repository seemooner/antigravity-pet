from dataclasses import replace
from unittest.mock import patch

import profile_backup
from pet_preferences import COSTUMES, Preferences
from quick_actions import MOUSE_ACTIONS
from test_placement import PetFixture


class CycleTests(PetFixture):
    def setUp(self):
        super().setUp()
        self.c = self.pet.controls

    def test_guard_and_skip(self):
        with patch("wardrobe.wear", return_value=False) as wear:
            self.c._wardrobe_open = True
            self.c.cycle_costume()
            self.c._wardrobe_open = False
            self.c.fullscreen_controller.yielded = True
            self.c.cycle_costume()
            wear.assert_not_called()
            self.c.fullscreen_controller.yielded = False
            self.c.cycle_costume()
            self.assertEqual(wear.call_count, 4)

        def swap(pet, key, match):
            self.c.cycle_costume()
            if key == "soda":
                return False
            pet.costume = key
            return True

        with patch("wardrobe.wear", swap):
            self.c.trigger_quick_action("next_costume")
            self.assertFalse(self.pet.isVisible())
            self.assertEqual(Preferences(self.prefs.path).options.costume, "rainbow")
            self.pet.show()
            with patch.object(self.pet, "dock", object()), patch.object(self.pet, "wake") as wake:
                self.c.cycle_costume()
                wake.assert_called_once()
                self.assertIsNone(self.pet.reaction_bubble)

    def test_failure(self):
        self.pet.costume = "carbon"
        self.prefs.save(replace(self.prefs.options, costume="carbon"))
        for broken in (False, True):
            def swap(pet, key, match):
                if broken and key == "carbon":
                    return False
                pet.costume = key
                return True
            with patch("wardrobe.wear", swap), patch.object(self.prefs, "save", return_value=False):
                self.c.cycle_costume()
            expected = "original" if broken else "carbon"
            self.assertEqual(self.pet.costume, expected)
            self.assertEqual(self.prefs.options.costume, expected)
            self.assertEqual(Preferences(self.prefs.path).options.costume, expected)

        # Triple failure: save fails, old costume restore fails, and base original restore also fails.
        self.pet.costume = "carbon"
        self.prefs.save(replace(self.prefs.options, costume="carbon"))
        notices = []

        def swap_triple(pet, key, match):
            if key in ("carbon", "original"):
                return False
            pet.costume = key
            return True

        with patch("wardrobe.wear", swap_triple), patch.object(
                self.prefs, "save", return_value=False), patch.object(
                self.c, "costume_notice", notices.append):
            self.c.cycle_costume()
        self.assertEqual(self.pet.costume, "volt")
        self.assertEqual(self.prefs.options.costume, "volt")
        self.assertEqual(Preferences(self.prefs.path).options.costume, "volt")
        self.assertIn("保留当前造型", notices[-1])

        # Compensation _save_key failure reports persistence failure clearly.
        self.pet.costume = "carbon"
        self.prefs.save(replace(self.prefs.options, costume="carbon"))
        with patch("wardrobe.wear", swap_triple), patch.object(
                self.prefs, "save", return_value=False), patch.object(
                self.prefs, "_save_key", return_value=False), patch.object(
                self.c, "costume_notice", notices.append):
            self.c.cycle_costume()
        self.assertIn("设置写入失败", notices[-1])

    def test_compatibility(self):
        self.prefs.save_interaction("middle_click", "next_costume")
        path = self.prefs.path.with_suffix(".json")
        profile_backup.export(self.c, path)
        with patch.dict(MOUSE_ACTIONS):
            MOUSE_ACTIONS.pop("next_costume")
            with self.assertRaises(ValueError):
                profile_backup.decode(path.read_bytes())

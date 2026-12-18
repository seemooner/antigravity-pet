import json
import unittest
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path

from preferences_import import adapt_legacy_settings, preview_preferences


class PreferencesPreviewTests(unittest.TestCase):
    def setUp(self):
        self.current = {
            "theme": "dark",
            "always_on_top": False,
            "random_peek": False,
            "refresh_minutes": 30,
            "quota_group": "Claude/GPT",
        }
        self.groups = ("Gemini", "Claude/GPT")

    def test_supplied_fixture_only_updates_the_four_present_fields(self):
        fixture = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic-preferences.json"
        old = json.loads(fixture.read_text(encoding="utf-8"))
        preview = preview_preferences(old, self.current, self.groups)

        self.assertEqual(
            {key: (row.suggested_value, row.fallback_reason) for key, row in preview.fields.items()},
            {
                "theme": ("light", None),
                "always_on_top": (False, "missing"),
                "random_peek": (True, None),
                "refresh_minutes": (10, None),
                "quota_group": ("Gemini", None),
            },
        )
        self.assertEqual(preview.unknown_keys, ())

    def test_explicit_boolean_values_and_strings_are_normalized(self):
        for raw, expected in (
            (True, True), (False, False), ("true", True), ("false", False),
            ("1", True), ("0", False), (" TRUE ", True), (" FaLsE ", False),
        ):
            with self.subTest(raw=raw):
                old = {"always_on_top": raw, "random_peek": raw}
                fields = preview_preferences(old, self.current, self.groups).fields
                for key in old:
                    self.assertIs(fields[key].suggested_value, expected)
                    self.assertIsNone(fields[key].fallback_reason)

    def test_truthy_or_falsey_non_boolean_encodings_keep_current_value(self):
        current = self.current | {"always_on_top": True, "random_peek": True}
        for raw in (None, 1, 0, "yes", "no", "on", "off", "", [], {}):
            with self.subTest(raw=raw):
                old = {"always_on_top": raw, "random_peek": raw}
                fields = preview_preferences(old, current, self.groups).fields
                for key in old:
                    self.assertIs(fields[key].suggested_value, True)
                    self.assertEqual(fields[key].fallback_reason, "invalid")

    def test_supported_refresh_intervals_include_explicit_manual_mode(self):
        for minutes in (0, 5, 10, 15, 30):
            for raw in (minutes, str(minutes)):
                with self.subTest(raw=raw):
                    preview = preview_preferences({"refresh_minutes": raw}, self.current, self.groups)
                    row = preview.fields["refresh_minutes"]
                    self.assertEqual(row.suggested_value, minutes)
                    self.assertIs(type(row.suggested_value), int)
                    self.assertIsNone(row.fallback_reason)

    def test_invalid_refresh_encodings_never_coerce_to_manual(self):
        for raw in (True, False, 7, -5, 10.0, " 10", "010", "+10", "10.0", "０", "", None, []):
            with self.subTest(raw=raw):
                preview = preview_preferences({"refresh_minutes": raw}, self.current, self.groups)
                row = preview.fields["refresh_minutes"]
                self.assertEqual(row.suggested_value, 30)
                self.assertEqual(row.fallback_reason, "invalid")

    def test_only_exact_dark_and_light_themes_are_accepted(self):
        current = self.current | {"theme": "light"}
        for raw in ("DARK", " light ", "system", 1, None, []):
            with self.subTest(raw=raw):
                preview = preview_preferences({"theme": raw}, current, self.groups)
                row = preview.fields["theme"]
                self.assertEqual(row.suggested_value, "light")
                self.assertEqual(row.fallback_reason, "invalid")
        preview = preview_preferences({"theme": "dark"}, current, self.groups)
        self.assertEqual(preview.fields["theme"].suggested_value, "dark")
        self.assertIsNone(preview.fields["theme"].fallback_reason)

    def test_group_match_is_exact_and_can_select_a_non_gemini_group(self):
        for raw in ("gemini", "Gemini ", "Previous group"):
            with self.subTest(raw=raw):
                preview = preview_preferences({"quota_group": raw}, self.current, self.groups)
                row = preview.fields["quota_group"]
                self.assertEqual(row.suggested_value, "Claude/GPT")
                self.assertEqual(row.fallback_reason, "unavailable")
        current = self.current | {"quota_group": "Gemini"}
        preview = preview_preferences({"quota_group": "Claude/GPT"}, current, self.groups)
        self.assertEqual(preview.fields["quota_group"].suggested_value, "Claude/GPT")
        self.assertIsNone(preview.fields["quota_group"].fallback_reason)

    def test_invalid_group_type_or_blank_name_is_distinct_from_unavailable(self):
        for raw in (None, 2, "", " \t ", []):
            with self.subTest(raw=raw):
                preview = preview_preferences({"quota_group": raw}, self.current, self.groups)
                row = preview.fields["quota_group"]
                self.assertEqual(row.suggested_value, "Claude/GPT")
                self.assertEqual(row.fallback_reason, "invalid")

    def test_no_available_groups_does_not_reset_current_group(self):
        preview = preview_preferences({"quota_group": "Gemini"}, self.current, ())
        self.assertEqual(preview.fields["quota_group"].suggested_value, "Claude/GPT")
        self.assertEqual(preview.fields["quota_group"].fallback_reason, "unavailable")

    def test_single_group_name_is_not_a_collection_of_options(self):
        with self.assertRaises(TypeError):
            preview_preferences({"quota_group": "Gem"}, self.current, "Gemini")

    def test_absent_current_values_are_not_replaced_with_invented_defaults(self):
        preview = preview_preferences({"theme": "light", "refresh_minutes": None}, {}, self.groups)
        self.assertEqual(preview.fields["theme"].suggested_value, "light")
        self.assertIsNone(preview.fields["theme"].fallback_reason)
        self.assertIsNone(preview.fields["refresh_minutes"].suggested_value)
        self.assertEqual(preview.fields["refresh_minutes"].fallback_reason, "invalid")
        self.assertIsNone(preview.fields["quota_group"].suggested_value)
        self.assertEqual(preview.fields["quota_group"].fallback_reason, "missing")

    def test_unknown_keys_are_reported_without_looking_up_their_values(self):
        class NamesOnlyExtras(Mapping):
            def __iter__(self):
                return iter(("start_hidden", "theme", "window_position", "credential"))

            def __len__(self):
                return 4

            def __getitem__(self, key):
                if key == "theme":
                    return "light"
                if key in ("start_hidden", "window_position", "credential"):
                    raise AssertionError(f"unexpected lookup of {key}")
                raise KeyError(key)

        preview = preview_preferences(NamesOnlyExtras(), self.current, self.groups)
        self.assertEqual(preview.unknown_keys, ("credential", "start_hidden", "window_position"))
        self.assertEqual(set(preview.fields), set(self.current))
        self.assertEqual(preview.fields["theme"].suggested_value, "light")

    def test_partial_preview_is_repeatable_and_does_not_mutate_inputs(self):
        old = {
            "theme": "light", "always_on_top": "false", "refresh_minutes": "foo",
            "quota_group": "former group", "window_position": {"x": 100},
        }
        current = self.current | {"always_on_top": True, "window_position": {"x": 200}}
        groups = list(self.groups)
        snapshots = deepcopy((old, current, groups))

        first = preview_preferences(old, current, groups)
        self.assertEqual(first, preview_preferences(old, current, groups))
        self.assertEqual(
            first,
            preview_preferences(dict(reversed(tuple(old.items()))), current, list(reversed(groups))),
        )
        self.assertEqual((old, current, groups), snapshots)
        self.assertEqual(
            {key: (row.suggested_value, row.fallback_reason) for key, row in first.fields.items()},
            {
                "theme": ("light", None),
                "always_on_top": (False, None),
                "random_peek": (False, "missing"),
                "refresh_minutes": (30, "invalid"),
                "quota_group": ("Claude/GPT", "unavailable"),
            },
        )

    def test_adapt_legacy_bailong_settings_maps_surface_on_top_and_group_without_reading_secrets(self):
        class SecretGuardedLegacy(Mapping):
            def __init__(self, surface: str):
                self._data = {
                    "schema": 2,
                    "on_top": True,
                    "theme": "bailong",
                    "theme_surface": surface,
                    "edge_docking": True,
                    "token_chart_range": "SECRET_DO_NOT_READ",
                }

            def __iter__(self):
                return iter(self._data)

            def __len__(self):
                return len(self._data)

            def __getitem__(self, key):
                if key in ("schema", "edge_docking", "token_chart_range"):
                    raise AssertionError(f"unexpected lookup of {key}")
                return self._data[key]

        adapted_light, is_legacy = adapt_legacy_settings(
            SecretGuardedLegacy("#fcfafc"),
            quota_group_text=" Gemini Models \n",
        )
        self.assertTrue(is_legacy)
        preview_light = preview_preferences(adapted_light, self.current, ("Gemini Models", "Claude/GPT"))
        self.assertEqual(preview_light.fields["theme"].suggested_value, "light")
        self.assertIsNone(preview_light.fields["theme"].fallback_reason)
        self.assertIs(preview_light.fields["always_on_top"].suggested_value, True)
        self.assertIsNone(preview_light.fields["always_on_top"].fallback_reason)
        self.assertEqual(preview_light.fields["quota_group"].suggested_value, "Gemini Models")
        self.assertIsNone(preview_light.fields["quota_group"].fallback_reason)
        self.assertNotIn("on_top", preview_light.unknown_keys)
        self.assertIn("token_chart_range", preview_light.unknown_keys)

        adapted_dark, is_legacy_dark = adapt_legacy_settings(SecretGuardedLegacy("#201c32"))
        self.assertTrue(is_legacy_dark)
        preview_dark = preview_preferences(adapted_dark, self.current, self.groups)
        self.assertEqual(preview_dark.fields["theme"].suggested_value, "dark")
        self.assertIsNone(preview_dark.fields["theme"].fallback_reason)

    def test_adapt_legacy_settings_passes_through_canonical_mapping_unchanged(self):
        canonical = {"theme": "light", "refresh_minutes": 10}
        adapted, is_legacy = adapt_legacy_settings(canonical, quota_group_text="Gemini")
        self.assertFalse(is_legacy)
        self.assertIs(adapted, canonical)


if __name__ == "__main__":
    unittest.main()

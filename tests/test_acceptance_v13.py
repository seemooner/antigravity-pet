"""V1.3 acceptance tests: WCAG contrast, keyboard reachability, shortcuts, and error prompts."""
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lz4 import block
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from chat_dialog import ChatDialog
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from quota_contract import Bucket
from quota_history import QuotaSnapshot, append_snapshot
from star_card_style import PALETTES, TOKENS, badge_style, card_style, menu_style
from token_panel import TokenDialog


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    channels = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(fg: str, bg: str) -> float:
    l1, l2 = _luminance(fg), _luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def _make_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((120, 80, 220, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    frame = [[0, len(chunk), 0, 0, 1, 1, 33]]
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": list(frame)}
        for name in ("idle", "lift", "hold", "land", "quota", "happy")
    }
    for side in ("left", "right"):
        tracks[f"edge_enter_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 21}
        tracks[f"edge_peek_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 78}
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


class WcagContrastTests(unittest.TestCase):
    def test_dual_theme_contrast_ratios_meet_wcag_aa_and_aaa_primary(self):
        for theme in ("dark", "light"):
            base, surface, _, ink, muted, violet, _, well = PALETTES[theme]
            tok = TOKENS[theme]
            for bg_name, bg in (
                ("base", base), ("surface", surface),
                ("surface_subtle", tok["surface_subtle"]), ("well", well),
            ):
                with self.subTest(theme=theme, pair=f"ink/{bg_name}"):
                    self.assertGreaterEqual(_contrast(ink, bg), 7.0)
            for bg_name, bg in (
                ("base", base), ("surface", surface),
                ("surface_subtle", tok["surface_subtle"]),
            ):
                with self.subTest(theme=theme, pair=f"muted/{bg_name}"):
                    self.assertGreaterEqual(_contrast(muted, bg), 4.5)
            with self.subTest(theme=theme, pair="on_accent/violet"):
                self.assertGreaterEqual(_contrast(tok["on_accent"], violet), 4.5)
            for kind in ("ok", "warn", "err", "info", "muted"):
                with self.subTest(theme=theme, pair=f"{kind}_fg/{kind}_bg"):
                    self.assertGreaterEqual(_contrast(tok[f"{kind}_fg"], tok[f"{kind}_bg"]), 4.5)
            with self.subTest(theme=theme, pair="error_banner"):
                self.assertGreaterEqual(_contrast(tok["err_fg"], tok["err_bg"]), 4.5)

    def test_qss_uses_single_font_family_without_fallback_list(self):
        # Qt 6.9.2 on Windows expands multi-entry QSS font-family lists into a ~53 MiB WS / ~25 MiB private cache.
        import re
        for theme in ("dark", "light"):
            for name, sheet in (
                ("card_style", card_style(theme)),
                ("menu_style", menu_style(theme)),
                ("badge_style", badge_style(theme)),
            ):
                with self.subTest(theme=theme, sheet=name):
                    self.assertNotIn("sans-serif", sheet.casefold())
                    for match in re.findall(r"font-family\s*:\s*([^;]+);", sheet):
                        self.assertNotIn(",", match, f"multi-font list in {name}: {match}")


class KeyboardAndErrorAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _assert_tab_focusable(self, widgets):
        for widget in widgets:
            self.assertTrue(
                bool(widget.focusPolicy() & Qt.TabFocus),
                f"{widget} missing Qt.TabFocus",
            )

    def test_keyboard_reachability_and_pet_shortcuts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            history = root / "quota-history.json"
            now = datetime.now(UTC)
            append_snapshot(
                history,
                QuotaSnapshot(now, {"Gemini": (Bucket("5h", 0.72, now + timedelta(hours=3)),)}),
            )
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), live_quota=True, history_path=history, preferences=prefs)
            try:
                with patch.object(pet.quota_client, "_launch"):
                    # SettingsDialog controls + Escape cancels without saving.
                    settings = pet.controls.settings
                    settings.open_current()
                    self._assert_tab_focusable((
                        settings.pet_size, settings.activity, settings.theme,
                        settings.top, settings.peek, settings.fullscreen_yield,
                        settings.refresh, settings.autostart, settings.hidden,
                        settings.import_button, settings.history_import_button,
                    ))
                    settings.theme.setCurrentIndex(settings.theme.findData("light"))
                    QTest.keyClick(settings, Qt.Key_Escape)
                    self.assertEqual(prefs.options.theme, "dark")

                    # DockQuota controls + accessible names.
                    quota = pet.quota_ui
                    self._assert_tab_focusable((
                        quota.groups, quota.refresh,
                        quota.history_view.bucket, quota.history_view.period,
                    ))
                    self.assertTrue(quota.groups.accessibleName())
                    self.assertTrue(quota.dial.accessibleName())

                    # TokenDialog controls.
                    tokens = TokenDialog(pet)
                    self._assert_tab_focusable((
                        tokens.metric_box, tokens.span, tokens.refresh,
                        tokens.chart_modes["both"], tokens.chart_modes["line"],
                        tokens.chart_modes["bar"], tokens.table,
                    ))

                    # ChatDialog controls.
                    chat = ChatDialog(pet)
                    self._assert_tab_focusable((
                        chat.conn_toggle, chat.url, chat.model, chat.key,
                        chat.input, chat.submit, chat.cancel, chat.clear,
                    ))

                    # Pet keyboard shortcuts execute cleanly.
                    pet.show()
                    for key in (Qt.Key_Space, Qt.Key_L, Qt.Key_P, Qt.Key_U, Qt.Key_R, Qt.Key_U, Qt.Key_Q, Qt.Key_S):
                        QTest.keyClick(pet, key)
                    self.assertTrue(settings.isVisible())
                    settings.hide()
                    quota.detail.hide()
            finally:
                pet.close()

    def test_migration_and_input_error_prompts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), live_quota=True, history_path=root / "q.json", preferences=prefs)
            try:
                with patch.object(pet.quota_client, "_launch"):
                    settings = pet.controls.settings
                    settings.open_current()
                    before = prefs.options

                    # 1. Corrupt, oversized, and non-dict JSON files display error banner cleanly.
                    bad_json = root / "bad.json"
                    bad_json.write_text("{broken", encoding="utf-8")
                    big_json = root / "big.json"
                    big_json.write_text('{"a":"' + "x" * 70_000 + '"}', encoding="utf-8")
                    list_json = root / "list.json"
                    list_json.write_text("[1, 2, 3]", encoding="utf-8")
                    for target in (bad_json, big_json, list_json):
                        settings.set_error("")
                        with patch("desktop_controls.QFileDialog.getOpenFileName", return_value=(str(target), "")):
                            settings.choose_import()
                        self.assertFalse(settings.error.isHidden())
                        self.assertEqual(prefs.options, before)

                    # 2. Unreadable SQLite path displays error banner cleanly.
                    bad_db = root / "bad.sqlite3"
                    bad_db.write_bytes(b"not a sqlite database")
                    settings.set_error("")
                    with patch("desktop_controls.QFileDialog.getOpenFileName", return_value=(str(bad_db), "")):
                        settings.choose_history_import()
                    self.assertFalse(settings.error.isHidden())

                    # 3. Preview dialog handles unknown keys, invalid values, and unavailable group.
                    preview = settings.open_import_preview({
                        "theme": "invalid-theme",
                        "quota_group": "MissingGroup",
                        "unknown_future_key": 123,
                    })
                    apply_btn = preview.findChild(QDialogButtonBox).button(QDialogButtonBox.Apply)
                    self.assertFalse(apply_btn.isEnabled())
                    preview.reject()

                    # 4. ChatDialog error prompts & auto-expand connection panel.
                    chat = ChatDialog(pet)
                    chat.set_connection_expanded(False)
                    for bad_url, model, key, msg, expected in (
                        ("http://example.org/v1", "m", "", "hi", "HTTPS"),
                        ("https://example.org/v1?x=1", "m", "", "hi", "HTTPS"),
                        ("https://example.org/v1", "", "", "hi", "模型"),
                        ("https://example.org/v1", "m", "中文密钥", "hi", "密钥"),
                    ):
                        chat.url.setText(bad_url)
                        chat.model.setText(model)
                        chat.key.setText(key)
                        chat.input.setText(msg)
                        chat.set_connection_expanded(False)
                        chat.send()
                        self.assertFalse(chat.conn_panel.isHidden())
                        self.assertIn(expected, chat.status.text())

                    # 5. TokenDialog missing dir / empty scan prompt.
                    tokens = TokenDialog(pet)
                    tokens.folder = root / "missing-dir"
                    tokens.loaded(None)
                    self.assertIn("没有可用计数", tokens.status.text())
            finally:
                pet.close()


if __name__ == "__main__":
    unittest.main()

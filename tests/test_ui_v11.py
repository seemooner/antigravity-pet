"""V1.1 UI foundation tests: tokens, Settings tabs, Quota freshness, and unified menus."""
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lz4 import block
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMenu

from dock_quota import DockQuota, classify_freshness
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from quota_card_state import QuotaGroupCard
from quota_contract import Bucket
from quota_history import QuotaSnapshot, append_snapshot
from star_card_style import Astrolabe, PALETTES, TOKENS, badge_style, card_style, menu_style


def _make_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((120, 80, 220, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    frame = [[0, len(chunk), 0, 0, 1, 1, 33]]
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": list(frame)}
        for name in ("idle", "lift", "hold", "land", "quota", "blink", "happy")
    }
    for side in ("left", "right"):
        tracks[f"edge_enter_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 21}
        tracks[f"edge_peek_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 78}
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


class _DummyState:
    def __init__(self, status):
        self.status = status


class DesignTokensTests(unittest.TestCase):
    def test_palettes_tokens_and_stylesheets_preserve_contract(self):
        for theme in ("dark", "light"):
            self.assertEqual(len(PALETTES[theme]), 8)
            for key in (
                "surface_hover", "surface_pressed", "surface_subtle",
                "ink_secondary", "on_accent", "accent_hover", "accent_pressed",
                "focus_ring", "ok_bg", "ok_fg", "warn_bg", "warn_fg",
                "err_bg", "err_fg", "info_bg", "info_fg", "muted_bg", "muted_fg",
            ):
                self.assertIn(key, TOKENS[theme])
            sheet = card_style(theme)
            self.assertIn("#primaryButton", sheet)
            self.assertIn("#quotaRefresh", sheet)
            self.assertIn("QTabBar::tab:selected", sheet)
            self.assertIn("QMenu", menu_style(theme))
            self.assertIn(PALETTES[theme][5], badge_style(theme))
        self.assertNotEqual(badge_style("dark"), badge_style("light"))
        self.assertNotEqual(menu_style("dark"), menu_style("light"))

    def test_classify_freshness_states(self):
        now = datetime.now(UTC)
        bucket = Bucket("5h", 0.65, now + timedelta(hours=3))
        fresh_card = QuotaGroupCard("Gemini", "fresh", now, timedelta(minutes=2), (bucket,), bucket, True)
        aged_card = QuotaGroupCard("Gemini", "fresh", now, timedelta(minutes=20), (bucket,), bucket, True)
        restored_card = QuotaGroupCard("Gemini", "restored", now, timedelta(minutes=2), (bucket,), bucket, True)
        retained_card = QuotaGroupCard("Gemini", "timeout_retained", now, timedelta(minutes=2), (bucket,), bucket, True)
        history_card = QuotaGroupCard("Gemini", "history_only", None, None, (), None, True)

        self.assertEqual(classify_freshness(_DummyState("fresh"), fresh_card, 5, busy=True)[0], "info")
        self.assertEqual(classify_freshness(None, None, 5, busy=False), ("muted", "模拟数据"))
        self.assertEqual(classify_freshness(_DummyState("empty"), None, 5, busy=False)[0], "muted")
        self.assertEqual(classify_freshness(_DummyState("offline"), None, 5, busy=False)[0], "err")
        self.assertEqual(classify_freshness(_DummyState("fresh"), history_card, 5, busy=False), ("warn", "仅有历史"))
        self.assertEqual(classify_freshness(_DummyState("timeout"), retained_card, 5, busy=False), ("warn", "缓存 · 刷新异常"))
        self.assertEqual(classify_freshness(_DummyState("cached"), restored_card, 5, busy=False), ("warn", "缓存数据"))
        self.assertEqual(classify_freshness(_DummyState("fresh"), aged_card, 5, busy=False), ("warn", "数据较旧"))
        self.assertEqual(classify_freshness(_DummyState("fresh"), fresh_card, 5, busy=False), ("ok", "实时最新"))


class UiFoundationWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_settings_tabs_cancel_save_migration_and_theme_sync(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            try:
                dialog = pet.controls.settings
                tabs = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
                self.assertEqual(tabs, ["外观与行为", "系统", "数据迁移"])
                self.assertTrue(dialog.tabs.widget(2).isAncestorOf(dialog.import_button))
                self.assertTrue(dialog.tabs.widget(2).isAncestorOf(dialog.history_import_button))
                self.assertFalse(dialog.history_import_button.isEnabled())

                dialog.open_current()
                self.assertEqual(dialog.tabs.currentIndex(), 0)
                self.assertTrue(dialog.error.isHidden())
                self.assertIn("Antigravity Pet 安装程序", dialog.autostart_hint.text())

                # Error banner toggles visibility cleanly.
                dialog.set_error("示例错误")
                self.assertFalse(dialog.error.isHidden())
                dialog.set_error("")
                self.assertTrue(dialog.error.isHidden())

                # Cancel discards edits.
                dialog.theme.setCurrentIndex(dialog.theme.findData("light"))
                dialog.pet_size.setCurrentIndex(dialog.pet_size.findData(320))
                dialog.reject()
                self.assertEqual(prefs.options.theme, "dark")
                self.assertEqual(prefs.options.pet_size, 256)

                # Save persists edits and syncs theme to custom widgets and preview dialog.
                dialog.open_current()
                dialog.theme.setCurrentIndex(dialog.theme.findData("light"))
                dialog.pet_size.setCurrentIndex(dialog.pet_size.findData(320))
                dialog.commit()
                self.assertEqual(prefs.options.theme, "light")
                self.assertEqual(prefs.options.pet_size, 320)

                dialog.open_current()
                self.assertEqual(dialog.theme.theme, "light")
                self.assertEqual(dialog.top.theme, "light")
                self.assertEqual(dialog.fullscreen_yield.theme, "light")

                # Import preview cancel leaves settings unchanged; apply saves valid fields.
                preview = dialog.open_import_preview({"theme": "dark", "random_peek": False})
                preview.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).click()
                self.assertEqual(prefs.options.theme, "light")
                self.assertTrue(prefs.options.random_peek)

                preview = dialog.open_import_preview({"theme": "dark", "random_peek": False})
                preview.findChild(QDialogButtonBox).button(QDialogButtonBox.Apply).click()
                self.assertEqual(prefs.options.theme, "dark")
                self.assertFalse(prefs.options.random_peek)
            finally:
                pet.close()

    def test_quota_card_theme_stale_astrolabe_and_floating_offset(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            history = root / "quota-history.json"
            stamp = datetime.now(UTC) - timedelta(hours=1)
            append_snapshot(
                history,
                QuotaSnapshot(
                    stamp,
                    {
                        "Gemini": (
                            Bucket("5h", 0.68, stamp + timedelta(hours=3)),
                            Bucket("weekly", 0.84, stamp + timedelta(days=5)),
                        ),
                        "Claude / GPT": (
                            Bucket("5h", 0.42, stamp + timedelta(hours=2)),
                        ),
                    },
                ),
            )
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), live_quota=True, history_path=history, preferences=prefs)
            try:
                with patch.object(pet.quota_client, "_launch"):
                    panel = pet.quota_ui
                    self.assertEqual(DockQuota.local_time(None), "未提供")
                    panel.set_theme("light")
                    self.assertEqual(panel.dial.theme, "light")
                    self.assertEqual(panel.groups.theme, "light")
                    self.assertEqual(panel.history_view.plot.theme, "light")
                    self.assertEqual(panel.badge.styleSheet(), badge_style("light"))
                    panel.set_theme("dark")
                    self.assertEqual(panel.badge.styleSheet(), badge_style("dark"))

                    # Restored cached state marks astrolabe stale and keeps contract wording.
                    self.assertIn("已恢复上次读数", panel.status.text())
                    self.assertTrue(panel.dial.stale)
                    self.assertIn("缓存数据", panel.freshness_badge.text())

                    # Floating detail vertical offset scales with pet height.
                    pet.move(100, 100)
                    pet.set_pet_size(256)
                    panel.position_detail()
                    self.assertEqual(panel.detail.y(), pet.y() + round(256 * 26 / 256))
                    pet.set_pet_size(320)
                    panel.position_detail()
                    self.assertEqual(panel.detail.y(), pet.y() + round(320 * 26 / 256))

                    # History-only group omits "上次成功".
                    client = pet.quota_client
                    client.state.groups = {"Gemini Models": (Bucket("5h", 0.55, stamp + timedelta(hours=3)),)}
                    client.state.status = "fresh"
                    panel.preferred_group = "Claude / GPT"
                    client.changed.emit()
                    self.assertIn("仅有历史记录", panel.status.text())
                    self.assertNotIn("上次成功", panel.status.text())
                    self.assertTrue(panel.dial.stale)

                    # Fresh recent reading clears stale flag.
                    fresh_stamp = datetime.now(UTC)
                    client.state.updated_at = fresh_stamp
                    client.state.groups = {"Gemini": (Bucket("5h", 0.77, fresh_stamp + timedelta(hours=4)),)}
                    panel.preferred_group = "Gemini"
                    client.changed.emit()
                    self.assertFalse(panel.dial.stale)
                    self.assertIn("实时最新", panel.freshness_badge.text())
                    self.assertIn("77%", panel.reading.text())
                    self.assertIn(panel.local_time(fresh_stamp + timedelta(hours=4)), panel.reading.text())
            finally:
                pet.close()

    def test_astrolabe_stale_accessibility_and_unified_menu_groups(self):
        dial = Astrolabe()
        dial.set_reading(0.5, "5 小时额度", stale=True)
        self.assertTrue(dial.stale)
        self.assertIn("缓存或较旧", dial.accessibleName())
        dial.set_reading(0.5, "5 小时额度", stale=False)
        self.assertFalse(dial.stale)
        self.assertNotIn("缓存", dial.accessibleName())

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            try:
                pet.show()
                right_menu = QMenu()
                tray_menu = QMenu()
                pet.populate_menu(right_menu, from_tray=False)
                pet.populate_menu(tray_menu, from_tray=True)
                seq = lambda m: ["---" if a.isSeparator() else a.text() for a in m.actions()]
                self.assertEqual(seq(right_menu), seq(tray_menu))
                items = seq(right_menu)
                interaction = next(a for a in right_menu.actions() if a.text() == "互动与陪伴").menu()
                self.assertEqual(items.count("---"), 2)
                actions_action = next(a for a in interaction.actions() if a.text() == "手动动作")
                self.assertIn("QMenu", actions_action.menu().styleSheet())
            finally:
                pet.close()

    def test_pet_hides_taskbar_button_with_tool_flag(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            try:
                self.assertEqual(pet.windowFlags() & Qt.WindowType_Mask, Qt.Tool)
                self.assertTrue(bool(pet.windowFlags() & Qt.FramelessWindowHint))
                self.assertTrue(pet.testAttribute(Qt.WA_QuitOnClose))
                pet.setWindowFlag(Qt.WindowStaysOnTopHint, False)
                self.assertEqual(pet.windowFlags() & Qt.WindowType_Mask, Qt.Tool)
            finally:
                pet.close()


if __name__ == "__main__":
    unittest.main()

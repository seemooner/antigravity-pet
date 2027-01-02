"""Settings for the independent desktop-pet profile."""
from dataclasses import asdict, dataclass, replace
import json

from global_hotkeys import DEFAULTS, normalize
from quick_actions import MOUSE_ACTIONS

from chat_presets import decode_presets, encode_presets
from placement import Placement
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths


FOCUS_GOALS = (0, 25, 45, 60, 90, 120)
REFRESH_MINUTES = (0, 5, 10, 15, 30)
COSTUMES = ("rainbow", "carbon", "volt", "original", "soda")
PET_SIZES = (256, 320)
ACTIVITY_LEVELS = ("quiet", "standard", "lively")


@dataclass(frozen=True)
class DesktopOptions:
    theme: str = "dark"
    always_on_top: bool = True
    random_peek: bool = True
    refresh_minutes: int = 5
    start_hidden: bool = False
    quota_group: str = ""
    pet_size: int = 256
    activity: str = "standard"
    fullscreen_yield: bool = True
    follow_cursor: bool = True
    greetings: bool = False
    care_minutes: int = 0
    costume: str = "original"
    match_colors: bool = True
    show_capsule: bool = True


class Preferences:
    def __init__(self, path=None):
        profile = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))
        self.path = Path(path) if path is not None else profile / "AntigravityPet" / "settings.ini"
        self.store = QSettings(str(self.path), QSettings.IniFormat)
        goal = self.store.value("focus/goal_minutes", 0)
        self.focus_goal = next((m for m in FOCUS_GOALS if str(m) == str(goal)), 0)
        theme = self.store.value("appearance/theme", "dark")
        minutes = self.store.value("quota/refresh_minutes", 5)
        raw_size = self.store.value("appearance/pet_size", 256)
        raw_activity = self.store.value("character/activity", "standard")
        from care import INTERVALS
        interval = str(self.store.value("care/minutes", 0))
        costume = self.store.value("appearance/costume", "original")
        self.options = DesktopOptions(
            costume=costume if costume in COSTUMES else "original",
            match_colors=self.bool_value("appearance/match_colors", True),
            show_capsule=self.bool_value("appearance/show_capsule", True),
            theme=theme if theme in ("dark", "light") else "dark",
            always_on_top=self.bool_value("desktop/always_on_top", True),
            random_peek=self.bool_value("desktop/random_peek", True),
            refresh_minutes=next((value for value in REFRESH_MINUTES if str(value) == str(minutes)), 5),
            start_hidden=self.bool_value("system/start_hidden", False),
            quota_group=self.store.value("quota/group", "", type=str),
            pet_size=next((value for value in PET_SIZES if str(value) == str(raw_size)), 256),
            activity=raw_activity if raw_activity in ACTIVITY_LEVELS else "standard",
            greetings=self.bool_value("care/greetings", False),
            care_minutes=next((m for m in INTERVALS if interval == str(m)), 0),
            follow_cursor=self.bool_value("character/follow_cursor", True),
            fullscreen_yield=self.bool_value("desktop/fullscreen_yield", True),
        )

        for name in ("double_click", "middle_click"):
            action = self.store.value("interaction/" + name, "", type=str)
            setattr(self, name, action if action in MOUSE_ACTIONS else "none")
        self.hotkeys_enabled = False
        self.hotkeys = DEFAULTS.copy()
        try:
            state = json.loads(self.store.value("hotkeys/state", ""))
            if isinstance(state, dict) and type(state.get("enabled")) is bool:
                self.hotkeys = normalize(state.get("bindings"))
                self.hotkeys_enabled = state["enabled"]
        except (ValueError, TypeError, RecursionError):
            pass
        self.chat_presets = decode_presets(self.store.value("chat/presets", "[]"))
        self.quota_alerts = self.bool_value("quota/alerts", False)
        try:
            self.placement = Placement(**json.loads(self.store.value("placement/state", "")))
        except (ValueError, TypeError, RecursionError):
            self.placement = None

    def save_hotkeys(self, enabled, bindings, *, force=False):
        bindings = normalize(bindings)
        if not force and (enabled, bindings) == (self.hotkeys_enabled, self.hotkeys):
            return True
        raw = json.dumps({"enabled": enabled, "bindings": bindings})
        if not self._save_key("hotkeys/state", raw):
            return False
        self.hotkeys_enabled, self.hotkeys = enabled, bindings
        return True

    def save_interaction(self, name, action, *, force=False):
        if name not in ("double_click", "middle_click") or action not in MOUSE_ACTIONS:
            return False
        if (force or getattr(self, name) != action) and not self._save_key("interaction/" + name, action):
            return False
        setattr(self, name, action)
        return True

    def save_chat_presets(self, items):
        items = tuple(items)
        try:
            raw = encode_presets(items)
        except ValueError:
            return False
        if not self._save_key("chat/presets", raw):
            return False
        self.chat_presets = items
        return True

    def save_placement(self, value):
        if value == self.placement:
            return True
        if not self._save_key("placement/state", json.dumps(asdict(value), ensure_ascii=False)):
            return False
        self.placement = value
        return True

    def save_focus_goal(self, minutes):
        if type(minutes) is not int or minutes not in FOCUS_GOALS:
            return False
        if not self._save_key("focus/goal_minutes", minutes):
            return False
        self.focus_goal = minutes
        return True

    @property
    def onboarding_seen(self):
        try:
            value = self.store.value("onboarding/seen", False)
            return self.store.status() != QSettings.NoError or str(value).lower() not in ("false", "0")
        except (OSError, RuntimeError, ValueError, TypeError):
            return True

    def mark_onboarding_seen(self):
        try:
            return self._save_key("onboarding/seen", True)
        except (OSError, RuntimeError, ValueError):
            return False

    def _save_key(self, key, value):
        # A fresh handle avoids carrying a sticky AccessError into the next attempt.
        store = QSettings(str(self.path), QSettings.IniFormat)
        existed, previous = store.contains(key), store.value(key)
        store.setValue(key, value)
        store.sync()
        if store.status() != QSettings.NoError:
            if existed:
                store.setValue(key, previous)
            else:
                store.remove(key)
            store.sync()
            return False
        return True

    def bool_value(self, key, default):
        value = self.store.value(key, default)
        return {"true": True, "false": False, "1": True, "0": False}.get(str(value).lower(), default)

    @staticmethod
    def _option_items(options):
        return (
            ("appearance/theme", options.theme), ("desktop/always_on_top", options.always_on_top),
            ("desktop/random_peek", options.random_peek), ("quota/refresh_minutes", options.refresh_minutes),
            ("system/start_hidden", options.start_hidden), ("quota/group", options.quota_group),
            ("appearance/pet_size", options.pet_size), ("character/activity", options.activity),
            ("appearance/costume", options.costume), ("appearance/match_colors", options.match_colors),
            ("appearance/show_capsule", options.show_capsule),
            ("desktop/fullscreen_yield", options.fullscreen_yield),
            ("character/follow_cursor", options.follow_cursor),
            ("care/greetings", options.greetings), ("care/minutes", options.care_minutes),
        )

    def settings_snapshot(self):
        keys = [key for key, _ in self._option_items(self.options)]
        keys.extend(("hotkeys/state", "interaction/double_click", "interaction/middle_click"))
        values = {k: (self.store.contains(k), self.store.value(k)) for k in keys}
        return values, self.options, self.hotkeys_enabled, self.hotkeys, self.double_click, self.middle_click

    def full_snapshot(self):
        saved = self.settings_snapshot()
        for key in ("focus/goal_minutes", "quota/alerts"):
            saved[0][key] = self.store.contains(key), self.store.value(key)
        return saved, self.focus_goal, self.quota_alerts

    def restore_full(self, snapshot):
        saved, self.focus_goal, self.quota_alerts = snapshot
        return self.restore_settings(saved) and self.full_snapshot() == snapshot

    def restore_settings(self, snapshot):
        values, self.options, self.hotkeys_enabled, self.hotkeys, self.double_click, self.middle_click = snapshot
        self.store = QSettings(str(self.path), QSettings.IniFormat)
        for key, (exists, value) in values.items():
            if exists:
                self.store.setValue(key, value)
            else:
                self.store.remove(key)
        self.store.sync()
        return self.store.status() == QSettings.NoError

    def save(self, options):
        for key, value in self._option_items(options):
            self.store.setValue(key, value)
        self.store.sync()
        if self.store.status() != QSettings.NoError:
            return False
        self.options = options
        return True

    def save_quota_alerts(self, enabled):
        if type(enabled) is not bool or not self._save_key("quota/alerts", enabled):
            return False
        self.quota_alerts = enabled
        return True

    def select_group(self, group):
        if not group or group == self.options.quota_group:
            return True
        key = "quota/group"
        store = QSettings(str(self.path), QSettings.IniFormat)
        store.sync()
        if store.status() != QSettings.NoError:
            return False
        previous = store.value(key)
        existed = store.contains(key)
        store.setValue(key, group)
        store.sync()
        if store.status() != QSettings.NoError:
            # QSettings shares pending updates by file even across instances.
            if existed:
                store.setValue(key, previous)
            else:
                store.remove(key)
            store.sync()
            return False
        self.options = replace(self.options, quota_group=group)
        return True

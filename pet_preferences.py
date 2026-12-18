"""Settings for the independent desktop-pet profile."""
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths


REFRESH_MINUTES = (0, 5, 10, 15, 30)


@dataclass(frozen=True)
class DesktopOptions:
    theme: str = "dark"
    always_on_top: bool = True
    random_peek: bool = True
    refresh_minutes: int = 5
    start_hidden: bool = False
    quota_group: str = ""


class Preferences:
    def __init__(self, path=None):
        profile = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))
        self.path = Path(path) if path is not None else profile / "AntigravityPet" / "settings.ini"
        self.store = QSettings(str(self.path), QSettings.IniFormat)
        theme = self.store.value("appearance/theme", "dark")
        minutes = self.store.value("quota/refresh_minutes", 5)
        self.options = DesktopOptions(
            theme=theme if theme in ("dark", "light") else "dark",
            always_on_top=self.bool_value("desktop/always_on_top", True),
            random_peek=self.bool_value("desktop/random_peek", True),
            refresh_minutes=next((value for value in REFRESH_MINUTES if str(value) == str(minutes)), 5),
            start_hidden=self.bool_value("system/start_hidden", False),
            quota_group=self.store.value("quota/group", "", type=str),
        )

    def bool_value(self, key, default):
        value = self.store.value(key, default)
        return {"true": True, "false": False, "1": True, "0": False}.get(str(value).lower(), default)

    def save(self, options):
        for key, value in (
            ("appearance/theme", options.theme), ("desktop/always_on_top", options.always_on_top),
            ("desktop/random_peek", options.random_peek), ("quota/refresh_minutes", options.refresh_minutes),
            ("system/start_hidden", options.start_hidden), ("quota/group", options.quota_group),
        ):
            self.store.setValue(key, value)
        self.store.sync()
        if self.store.status() != QSettings.NoError:
            return False
        self.options = options
        return True

    def select_group(self, group):
        if group and group != self.options.quota_group:
            return self.save(replace(self.options, quota_group=group))
        return True

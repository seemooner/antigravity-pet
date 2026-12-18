"""Preview migration of the desktop pet's allowlisted preferences."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
import re
from typing import Literal


_FIELDS = ("theme", "always_on_top", "random_peek", "refresh_minutes", "quota_group")
_HEX_COLOR = re.compile(r"^#([0-9a-fA-F]{6})$")
_BOOL_TEXT = {"true": True, "false": False, "1": True, "0": False}
_REFRESH_MINUTES = (0, 5, 10, 15, 30)
_REFRESH_TEXT = {str(value): value for value in _REFRESH_MINUTES}
_MISSING = object()
FallbackReason = Literal["missing", "invalid", "unavailable"]


@dataclass(frozen=True)
class FieldPreview:
    suggested_value: object
    fallback_reason: FallbackReason | None


@dataclass(frozen=True)
class PreferencesPreview:
    fields: dict[str, FieldPreview]
    unknown_keys: tuple[str, ...]


def _normalize(name: str, value: object) -> str | bool | int | None:
    if name in ("always_on_top", "random_peek"):
        if type(value) is bool:
            return value
        if isinstance(value, str):
            return _BOOL_TEXT.get(value.strip().lower())
    elif name == "refresh_minutes":
        if type(value) is int and value in _REFRESH_MINUTES:
            return value
        if isinstance(value, str):
            return _REFRESH_TEXT.get(value)
    elif name == "theme":
        if isinstance(value, str) and value in ("dark", "light"):
            return value
    elif name == "quota_group" and isinstance(value, str) and value.strip():
        return value
    return None


def preview_preferences(
    old: Mapping[str, object],
    current: Mapping[str, object],
    available_groups: Collection[str],
) -> PreferencesPreview:
    """Return per-field suggestions without reading unknown values or applying settings."""
    if isinstance(available_groups, str):
        raise TypeError("available_groups must be a collection of names, not a single string")
    fields: dict[str, FieldPreview] = {}
    for name in _FIELDS:
        raw = old.get(name, _MISSING)
        reason: FallbackReason
        if raw is _MISSING:
            reason = "missing"
        else:
            value = _normalize(name, raw)
            if value is None:
                reason = "invalid"
            elif name == "quota_group" and value not in available_groups:
                reason = "unavailable"
            else:
                fields[name] = FieldPreview(value, None)
                continue
        fields[name] = FieldPreview(current.get(name), reason)

    unknown_keys = tuple(sorted(name for name in old if name not in _FIELDS))
    return PreferencesPreview(fields, unknown_keys)


def adapt_legacy_settings(
    raw: Mapping[str, object],
    *,
    quota_group_text: str | None = None,
) -> tuple[Mapping[str, object], bool]:
    """Adapt Bailong settings-ag.json schema for read-only migration preview without reading unmapped values."""
    keys = frozenset(raw)
    if not ("schema" in keys and any(key in keys for key in ("on_top", "theme_surface", "edge_docking"))):
        return raw, False

    adapted: dict[str, object] = {}
    has_canonical_top = "always_on_top" in keys
    theme_value = raw["theme"] if "theme" in keys else _MISSING
    used_surface = False
    if theme_value not in ("dark", "light") and "theme_surface" in keys:
        surface = raw["theme_surface"]
        match = _HEX_COLOR.fullmatch(surface) if isinstance(surface, str) else None
        if match:
            hex_rgb = match.group(1)
            r, g, b = int(hex_rgb[0:2], 16), int(hex_rgb[2:4], 16), int(hex_rgb[4:6], 16)
            luminance = 0.299 * r + 0.587 * g + 0.114 * b
            adapted["theme"] = "light" if luminance >= 128 else "dark"
            used_surface = True

    for key in keys:
        if key == "theme" and "theme" in adapted:
            continue
        if key in _FIELDS:
            adapted[key] = raw[key]
        elif key == "on_top":
            if not has_canonical_top:
                adapted["always_on_top"] = raw["on_top"]
            else:
                adapted["on_top"] = None
        elif key == "theme_surface" and used_surface:
            continue
        else:
            adapted[key] = None

    if "quota_group" not in adapted and isinstance(quota_group_text, str) and quota_group_text.strip():
        adapted["quota_group"] = quota_group_text.strip()

    return adapted, True

"""Preview migration of the desktop pet's allowlisted preferences."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Literal


_FIELDS = ("theme", "always_on_top", "random_peek", "refresh_minutes", "quota_group")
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

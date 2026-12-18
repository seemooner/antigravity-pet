"""Project already-loaded quota state without reading or writing history."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Literal

from quota_contract import Bucket


RefreshStatus = Literal[
    "empty", "restored", "refreshing", "fresh", "timeout",
    "signed_out", "offline", "unsupported_response",
]
SourceStatus = Literal[
    "empty", "restored", "refreshing", "fresh", "timeout",
    "timeout_retained", "retained", "history_only",
]
_REFRESH_STATUSES = {
    "empty", "restored", "refreshing", "fresh", "timeout",
    "signed_out", "offline", "unsupported_response",
}


def _require_aware(value: datetime, parameter: str) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"{parameter} must be timezone-aware")


@dataclass(frozen=True)
class QuotaSnapshot:
    updated_at: datetime
    groups: Mapping[str, tuple[Bucket, ...]]

    def __post_init__(self) -> None:
        _require_aware(self.updated_at, "updated_at")
        groups = {name: tuple(buckets) for name, buckets in self.groups.items()}
        object.__setattr__(self, "groups", MappingProxyType(groups))


@dataclass(frozen=True)
class QuotaGroupCard:
    name: str
    source_status: SourceStatus
    updated_at: datetime | None
    age: timedelta | None
    buckets: tuple[Bucket, ...]
    primary_bucket: Bucket | None
    has_history: bool


@dataclass(frozen=True)
class QuotaCardState:
    refresh_status: RefreshStatus
    source_status: SourceStatus
    selected: QuotaGroupCard | None
    groups: tuple[QuotaGroupCard, ...]
    history_damaged: bool

    @property
    def selected_group(self) -> str | None:
        return self.selected.name if self.selected is not None else None


def _source_status(refresh_status: RefreshStatus, has_reading: bool) -> SourceStatus:
    if refresh_status == "refreshing":
        return "refreshing"
    if refresh_status == "timeout":
        return "timeout_retained" if has_reading else "timeout"
    if not has_reading:
        return "empty"
    if refresh_status in ("empty", "restored"):
        return "restored"
    return "fresh" if refresh_status == "fresh" else "retained"


def _is_five_hour(bucket: Bucket) -> bool:
    window = "".join(char for char in bucket.window.casefold() if char not in " -_")
    return window in {"5h", "5hr", "5hrs", "5hour", "5hours", "5小时", "pt5h"}


def project_quota_card(
    *,
    refresh_status: RefreshStatus,
    latest_success: QuotaSnapshot | None,
    selected_group: str | None,
    history_groups: Iterable[str],
    now: datetime,
    history_damaged: bool = False,
) -> QuotaCardState:
    """Preserve source truth and choose the visible group from known names."""
    _require_aware(now, "now")
    if refresh_status not in _REFRESH_STATUSES:
        raise ValueError(f"Unknown refresh status: {refresh_status!r}")

    history = dict.fromkeys(history_groups)
    live: dict[str, QuotaGroupCard] = {}
    if latest_success is not None:
        updated_at = latest_success.updated_at
        age = max(timedelta(0), now.astimezone(timezone.utc) - updated_at.astimezone(timezone.utc))
        live_source = _source_status(refresh_status, has_reading=True)
        for name, buckets in latest_success.groups.items():
            if buckets:
                primary = next((bucket for bucket in buckets if _is_five_hour(bucket)), buckets[0])
                live[name] = QuotaGroupCard(
                    name, live_source, updated_at, age, buckets, primary, name in history,
                )

    groups = live | {
        name: QuotaGroupCard(name, "history_only", None, None, (), None, True)
        for name in history if name not in live
    }
    selected = groups.get(selected_group) if selected_group is not None else None
    if selected is None:
        fallback = live or groups
        selected = fallback.get("Gemini") or next(iter(fallback.values()), None)

    source = selected.source_status if selected else _source_status(refresh_status, has_reading=False)
    return QuotaCardState(refresh_status, source, selected, tuple(groups.values()), history_damaged)

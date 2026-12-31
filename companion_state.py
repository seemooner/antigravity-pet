"""Offline companion state, stages, milestones, and gentle feedback tuning (no Qt)."""
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


SCHEMA_VERSION = 1
DAILY_POINT_CAP = 20
PRESENCE_POINTS = 6
INTERACTION_POINTS = 2
INTERACTION_KINDS = ("tap", "manual", "quota", "peek", "chat")


@dataclass(frozen=True)
class CompanionStage:
    level: int
    id: str
    name: str
    title: str
    min_days: int
    min_points: int
    note: str
    feedback_label: str


@dataclass(frozen=True)
class MilestoneSpec:
    id: str
    title: str
    description: str


@dataclass(frozen=True)
class CompanionSnapshot:
    first_met_date: str | None
    active_days: tuple[str, ...]
    total_points: int
    daily_points_date: str | None
    daily_points_earned: int
    interactions: dict[str, int]
    milestones: dict[str, str]

    @property
    def active_days_count(self) -> int:
        return len(self.active_days)

    @property
    def total_interactions(self) -> int:
        return sum(self.interactions.values())


@dataclass(frozen=True)
class StageProgress:
    current: CompanionStage
    next_stage: CompanionStage | None
    ratio: float
    hint: str


STAGES = (
    CompanionStage(
        1,
        "meet",
        "初遇伙伴",
        "新来的同桌",
        0,
        0,
        "刚开始在桌角一起工作，轻点或贴边随时打个招呼",
        "标准回应",
    ),
    CompanionStage(
        2,
        "familiar",
        "熟悉同桌",
        "常驻搭子",
        3,
        30,
        "已经熟悉你的桌面节奏，安静陪伴也能很有默契",
        "标准回应",
    ),
    CompanionStage(
        3,
        "sync",
        "默契搭档",
        "默契搭档",
        7,
        90,
        "一周以上的并肩协作，查星盘、写代码都更顺手了",
        "默契微调",
    ),
    CompanionStage(
        4,
        "starlight",
        "星光挚友",
        "星光挚友",
        21,
        220,
        "二十余个相伴的日子，轻点互动会多一分温柔回应",
        "温柔回应",
    ),
    CompanionStage(
        5,
        "constellation",
        "常伴星辰",
        "星辰知己",
        45,
        480,
        "长久安静的桌面陪伴，每一次驻足都值得留念",
        "星辰回应",
    ),
)

MILESTONES = (
    MilestoneSpec("first_met", "初次相遇", "第一次在桌面开启陪伴记录"),
    MilestoneSpec("week_together", "七日同行", "累计陪伴达到 7 天"),
    MilestoneSpec("month_together", "满月之约", "累计陪伴达到 30 天"),
    MilestoneSpec("gentle_pats", "轻点默契", "累计轻点互动达到 20 次"),
    MilestoneSpec("star_gazer", "星盘常客", "累计查阅星盘或额度达到 10 次"),
    MilestoneSpec("chat_confidant", "桌角闲谈", "与 Gemini 完成 5 次闲聊回复"),
)
_MILESTONE_IDS = frozenset(spec.id for spec in MILESTONES)


def _validate_iso_date(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected ISO date string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected canonical YYYY-MM-DD date")
    return value


def _non_negative_int(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected non-negative integer for {name}")
    return value


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def empty_snapshot() -> CompanionSnapshot:
    return CompanionSnapshot(
        first_met_date=None,
        active_days=(),
        total_points=0,
        daily_points_date=None,
        daily_points_earned=0,
        interactions={kind: 0 for kind in INTERACTION_KINDS},
        milestones={},
    )


def memorial_greeting(snapshot: CompanionSnapshot, day: date) -> str:
    """Use recorded milestone dates, never infer active days from elapsed time."""
    if not snapshot.first_met_date:
        return ""
    first = date.fromisoformat(snapshot.first_met_date)
    if day < first:
        return ""
    if day == first:
        return "初次相遇 · 今天起，桌角有我陪你。"
    try:
        anniversary = first.replace(year=day.year)
    except ValueError:  # February 29 in a non-leap year
        anniversary = date(day.year, 2, 28)
    if day == anniversary:
        return f"相遇 {day.year - first.year} 周年 · 谢谢你又陪我走过四季。"
    if snapshot.milestones.get("month_together") == day.isoformat():
        return "满月之约 · 攒够了三十个一起度过的日子。"
    if snapshot.milestones.get("week_together") == day.isoformat():
        return "七日同行 · 第七次和你说，今天也辛苦啦。"
    return ""


def resolve_stage(snapshot: CompanionSnapshot) -> CompanionStage:
    days = snapshot.active_days_count
    points = snapshot.total_points
    current = STAGES[0]
    for stage in STAGES:
        if days >= stage.min_days and points >= stage.min_points:
            current = stage
    return current


def stage_progress(snapshot: CompanionSnapshot) -> StageProgress:
    current = resolve_stage(snapshot)
    idx = STAGES.index(current)
    if idx >= len(STAGES) - 1:
        return StageProgress(current, None, 1.0, "已抵达最高陪伴阶段，继续安静相伴")
    next_stage = STAGES[idx + 1]
    days = snapshot.active_days_count
    points = snapshot.total_points
    day_frac = 1.0 if next_stage.min_days == 0 or days >= next_stage.min_days else days / next_stage.min_days
    pt_frac = 1.0 if next_stage.min_points == 0 or points >= next_stage.min_points else points / next_stage.min_points
    ratio = round(0.5 * day_frac + 0.5 * pt_frac, 4)
    parts = []
    rem_days = max(0, next_stage.min_days - days)
    rem_pts = max(0, next_stage.min_points - points)
    if rem_days > 0:
        parts.append(f"{rem_days} 天")
    if rem_pts > 0:
        parts.append(f"{rem_pts} 点陪伴值")
    hint = f"距离「{next_stage.name}」还需 {' · '.join(parts)}" if parts else f"即将晋升「{next_stage.name}」"
    return StageProgress(current, next_stage, ratio, hint)


def tune_tap_feedback(
    stage_level: int,
    track: str,
    available_tracks: Collection[str],
    *,
    tap_count: int,
) -> str:
    if stage_level < 3 or track != "tail_glance" or tap_count <= 0 or "happy" not in available_tracks:
        return track
    if stage_level == 3 and tap_count % 4 == 0:
        return "happy"
    if stage_level >= 4 and tap_count % 2 == 0:
        return "happy"
    return track


def milestone_progress(snapshot: CompanionSnapshot) -> dict[str, tuple[int, int]]:
    days = snapshot.active_days_count
    return {
        "first_met": (days, 1),
        "week_together": (days, 7),
        "month_together": (days, 30),
        "gentle_pats": (snapshot.interactions.get("tap", 0), 20),
        "star_gazer": (snapshot.interactions.get("quota", 0), 10),
        "chat_confidant": (snapshot.interactions.get("chat", 0), 5),
    }


def evaluate_milestones(snapshot: CompanionSnapshot, today_iso: str) -> dict[str, str]:
    today = _validate_iso_date(today_iso)
    achieved = {k: v for k, v in snapshot.milestones.items() if k in _MILESTONE_IDS}
    for spec_id, (count, target) in milestone_progress(snapshot).items():
        if count >= target and spec_id not in achieved:
            achieved[spec_id] = today
    return achieved


def _decode_snapshot(raw: object) -> CompanionSnapshot:
    if not isinstance(raw, dict):
        raise ValueError("Expected JSON object")
    if type(raw.get("version")) is not int or raw["version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported companion state version")

    raw_days = raw.get("active_days")
    if not isinstance(raw_days, list):
        raise ValueError("Expected active_days list")
    days = tuple(sorted({_validate_iso_date(item) for item in raw_days}))

    raw_first = raw.get("first_met_date")
    first_met = None if raw_first is None else _validate_iso_date(raw_first)
    if days and (first_met is None or days[0] < first_met):
        first_met = days[0]

    total_points = _non_negative_int(raw.get("total_points", 0), "total_points")
    raw_daily_date = raw.get("daily_points_date")
    daily_date = None if raw_daily_date is None else _validate_iso_date(raw_daily_date)
    daily_earned = _non_negative_int(raw.get("daily_points_earned", 0), "daily_points_earned")

    raw_interactions = raw.get("interactions")
    if not isinstance(raw_interactions, dict):
        raise ValueError("Expected interactions dict")
    interactions = {}
    for kind in INTERACTION_KINDS:
        interactions[kind] = _non_negative_int(raw_interactions.get(kind, 0), f"interactions.{kind}")

    raw_milestones = raw.get("milestones", {})
    if not isinstance(raw_milestones, dict):
        raise ValueError("Expected milestones dict")
    milestones = {
        key: _validate_iso_date(value)
        for key, value in raw_milestones.items()
        if key in _MILESTONE_IDS
    }

    return CompanionSnapshot(
        first_met_date=first_met,
        active_days=days,
        total_points=total_points,
        daily_points_date=daily_date,
        daily_points_earned=daily_earned,
        interactions=interactions,
        milestones=milestones,
    )


def _encode_snapshot(snapshot: CompanionSnapshot) -> dict:
    return {
        "version": SCHEMA_VERSION,
        "first_met_date": snapshot.first_met_date,
        "active_days": list(snapshot.active_days),
        "total_points": snapshot.total_points,
        "daily_points_date": snapshot.daily_points_date,
        "daily_points_earned": snapshot.daily_points_earned,
        "interactions": {kind: int(snapshot.interactions.get(kind, 0)) for kind in INTERACTION_KINDS},
        "milestones": dict(sorted(snapshot.milestones.items())),
    }


class CompanionStore:
    """Atomic offline JSON store for calm desktop companionship metrics."""

    def __init__(self, path: Path | str | None = None, *, today_provider=None):
        self.path = Path(path) if path is not None else None
        self._today = today_provider or (lambda: date.today().isoformat())
        self.recovered_from_corrupt = False
        self.snapshot = self._load()

    def _load(self) -> CompanionSnapshot:
        if self.path is None or not self.path.exists():
            return empty_snapshot()
        try:
            with self.path.open(encoding="utf-8") as file:
                raw = json.load(file, object_pairs_hook=_no_duplicate_keys)
            return _decode_snapshot(raw)
        except (OSError, ValueError, TypeError, KeyError):
            self.recovered_from_corrupt = True
            return empty_snapshot()

    def _save(self, snapshot: CompanionSnapshot) -> None:
        if self.path is None:
            return
        document = _encode_snapshot(snapshot)
        temporary_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = Path(file.name)
                json.dump(document, file, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary_path, self.path)
            temporary_path = None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def _apply_presence(self, snap: CompanionSnapshot, today: str) -> tuple[CompanionSnapshot, bool]:
        if today in snap.active_days:
            return snap, False
        active_days = tuple(sorted((*snap.active_days, today)))
        first_met = today if snap.first_met_date is None else min(snap.first_met_date, today)
        daily_earned = snap.daily_points_earned if snap.daily_points_date == today else 0
        award = min(PRESENCE_POINTS, max(0, DAILY_POINT_CAP - daily_earned))
        updated = CompanionSnapshot(
            first_met_date=first_met,
            active_days=active_days,
            total_points=snap.total_points + award,
            daily_points_date=today,
            daily_points_earned=daily_earned + award,
            interactions=dict(snap.interactions),
            milestones=dict(snap.milestones),
        )
        milestones = evaluate_milestones(updated, today)
        if milestones != updated.milestones:
            updated = CompanionSnapshot(
                first_met_date=updated.first_met_date,
                active_days=updated.active_days,
                total_points=updated.total_points,
                daily_points_date=updated.daily_points_date,
                daily_points_earned=updated.daily_points_earned,
                interactions=updated.interactions,
                milestones=milestones,
            )
        return updated, True

    def record_presence(self, today_iso: str | None = None) -> bool:
        today = _validate_iso_date(today_iso if today_iso is not None else self._today())
        updated, changed = self._apply_presence(self.snapshot, today)
        if not changed:
            return False
        self.snapshot = updated
        self._save(self.snapshot)
        return True

    def record_interaction(self, kind: str, today_iso: str | None = None) -> CompanionSnapshot:
        if kind not in INTERACTION_KINDS:
            raise ValueError(f"Unsupported interaction kind: {kind}")
        today = _validate_iso_date(today_iso if today_iso is not None else self._today())
        base_snap, _ = self._apply_presence(self.snapshot, today)
        daily_earned = base_snap.daily_points_earned if base_snap.daily_points_date == today else 0
        award = min(INTERACTION_POINTS, max(0, DAILY_POINT_CAP - daily_earned))
        interactions = dict(base_snap.interactions)
        interactions[kind] = interactions.get(kind, 0) + 1
        updated = CompanionSnapshot(
            first_met_date=base_snap.first_met_date,
            active_days=base_snap.active_days,
            total_points=base_snap.total_points + award,
            daily_points_date=today,
            daily_points_earned=daily_earned + award,
            interactions=interactions,
            milestones=dict(base_snap.milestones),
        )
        milestones = evaluate_milestones(updated, today)
        if milestones != updated.milestones:
            updated = CompanionSnapshot(
                first_met_date=updated.first_met_date,
                active_days=updated.active_days,
                total_points=updated.total_points,
                daily_points_date=updated.daily_points_date,
                daily_points_earned=updated.daily_points_earned,
                interactions=updated.interactions,
                milestones=milestones,
            )
        self.snapshot = updated
        self._save(self.snapshot)
        return self.snapshot

    def reset(self) -> CompanionSnapshot:
        self.snapshot = empty_snapshot()
        self.recovered_from_corrupt = False
        self._save(self.snapshot)
        return self.snapshot

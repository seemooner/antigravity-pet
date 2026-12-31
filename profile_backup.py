"""Mode A portable profile. No Qt imports required for the wire format."""
from dataclasses import asdict, replace
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

import companion_state as companion
import focus_store
import memory_schema
import quick_actions
from hotkey_schema import normalize

LIMIT = 256 * 1024
MAX_COUNT = 10 ** 9
LABELS = {"preferences": "偏好与快捷键", "companion": "陪伴记录", "focus": "专注统计",
          "memory_book": "手记"}
CHOICES = dict(theme=("dark", "light"), refresh_minutes=(0, 5, 10, 15, 30),
               activity=("quiet", "standard", "lively"), pet_size=(256, 320),
               care_minutes=(0, 30, 45, 60, 90), focus_goal=(0, 25, 45, 60, 90, 120),
               costume=("rainbow", "carbon", "volt", "original", "soda"))
FLAGS = {"always_on_top", "random_peek", "start_hidden", "fullscreen_yield", "follow_cursor",
         "greetings", "match_colors", "show_capsule", "quota_alerts", "hotkeys_enabled"}
EXTRA = ("focus_goal", "quota_alerts", "double_click", "middle_click", "hotkeys_enabled", "hotkeys")


def require(condition):
    if not condition:
        raise ValueError("备份格式或数据无效")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def validate_preferences(p):
    require(isinstance(p, dict) and p.keys() == FLAGS | CHOICES.keys() | set(EXTRA))
    for name, choices in CHOICES.items():
        require(type(p[name]) is type(choices[0]) and p[name] in choices)
    require(all(type(p[k]) is bool for k in FLAGS))
    for k in ("double_click", "middle_click"):
        require(isinstance(p[k], str) and p[k] in quick_actions.MOUSE_ACTIONS)
    require(normalize(p["hotkeys"]) == p["hotkeys"])


def validate_companion(data):
    require(isinstance(data, dict) and data.keys() == companion._encode_snapshot(companion.empty_snapshot()).keys())
    require(type(data["version"]) is int and data["version"] == 1)
    require(isinstance(data["interactions"], dict)
            and data["interactions"].keys() == set(companion.INTERACTION_KINDS))
    require(isinstance(data["milestones"], dict)
            and data["milestones"].keys() <= {m.id for m in companion.MILESTONES})
    for v in (data["total_points"], data["daily_points_earned"], *data["interactions"].values()):
        require(type(v) is int and 0 <= v <= MAX_COUNT)
    require(data["daily_points_earned"] <= companion.DAILY_POINT_CAP)
    days = data["active_days"]
    require(isinstance(days, list))
    for day in [*days, *data["milestones"].values()]:
        companion._validate_iso_date(day)
    for key in ("first_met_date", "daily_points_date"):
        if data[key] is not None:
            companion._validate_iso_date(data[key])
    require(days == sorted(set(days)) and (not days or data["first_met_date"] == days[0]))


def validate(doc):
    require(isinstance(doc, dict) and doc.keys() == {"schema_version", "app_version", "exported_at", "sections"})
    require(type(doc["schema_version"]) is int and doc["schema_version"] == 1)
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", doc["app_version"]))
    stamp = doc["exported_at"]
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", stamp))
    datetime.fromisoformat(stamp)
    sections = doc["sections"]
    require(isinstance(sections, dict) and sections and sections.keys() <= LABELS.keys())
    for name, data in sections.items():
        if name == "preferences":
            validate_preferences(data)
        elif name == "companion":
            validate_companion(data)
        elif name == "focus":
            require(focus_store.valid(data))
            require(data["total_sessions"] <= MAX_COUNT and data["total_minutes"] <= MAX_COUNT)
            require(all(row["sessions"] <= MAX_COUNT and row["minutes"] <= MAX_COUNT
                        for row in data["daily"].values()))
        else:
            memory_schema.validate(data)
            require(all(date.fromisoformat(d).isoformat() == d for d in data["days"]))
    return doc


def decode(raw):
    require(isinstance(raw, bytes) and len(raw) <= LIMIT)
    try:
        return validate(json.loads(raw.decode("utf8"), object_pairs_hook=unique,
                                   parse_constant=lambda _: require(False)))
    except (TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("备份内容无效") from exc


def encode(sections, version):
    raw = json.dumps(dict(schema_version=1, app_version=version,
                          exported_at=datetime.now(timezone.utc).isoformat(), sections=sections),
                     ensure_ascii=False, allow_nan=False).encode("utf8")
    decode(raw)
    return raw


def safe_path(path, protected=()):
    path = Path(path)
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if part == path:
                break
            raise
        require(not stat.S_ISLNK(info.st_mode) and not (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
        require(stat.S_ISREG(info.st_mode) if part == path else stat.S_ISDIR(info.st_mode))
    for other in protected:
        if other:
            require(path.resolve() != Path(other).resolve())
            if path.exists() and Path(other).exists():
                require(not path.samefile(other))
    return path


def read_limited(path):
    with safe_path(path).open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT)
    return raw


def atomic_write(path, raw, protected=()):
    path = safe_path(path, protected)
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            os.replace(temporary, path)
        finally:
            output.close()
            temporary.unlink(missing_ok=True)


def stores(c):
    return {"companion": c.pet.companion, "focus": c.focus_session.store, "memory_book": c.pet.book}


def protected(c):
    return [c.preferences.path, *(s.path for s in stores(c).values()),
            getattr(c.pet.personal, "path", None), getattr(c.pet.quota_client, "history_path", None)]


def damaged(c):
    return {n for n, s in stores(c).items()
            if getattr(s, "recovered_from_corrupt", False) or getattr(s, "read_failed", False)}


def export(c, path):
    from diagnostics import VERSION
    require(not damaged(c))
    p = c.preferences
    options = asdict(p.options)
    options.pop("quota_group")
    options.update({k: getattr(p, k) for k in EXTRA})
    sections = dict(preferences=options, companion=companion._encode_snapshot(c.pet.companion.snapshot),
                    focus=c.focus_session.store.data, memory_book=c.pet.book.data)
    atomic_write(path, encode(sections, VERSION), protected(c))


def original(path):
    try:
        return safe_path(path).read_bytes()
    except FileNotFoundError:
        return None


def snapshot(c, sections):
    from copy import deepcopy
    before = {}
    if "preferences" in sections:
        c.preferences.store.sync()
        before["preferences"] = c.preferences.full_snapshot()
        before["ini"] = original(c.preferences.path)
    for name, store in stores(c).items():
        if name in sections:
            state = {k: v for k, v in vars(store).items() if not callable(v) and k != "last_contact"}
            before[name] = original(store.path), deepcopy(state)
    return before


def save_options(c, data):
    p = c.preferences
    options = replace(p.options, **{k: v for k, v in data.items() if k not in EXTRA})
    require(p.save(options) and p.save_focus_goal(data["focus_goal"])
            and p.save_quota_alerts(data["quota_alerts"])
            and p.save_hotkeys(data["hotkeys_enabled"], data["hotkeys"], force=True))
    for k in ("double_click", "middle_click"):
        require(p.save_interaction(k, data[k], force=True))


def write_section(store, name, data):
    if name == "focus":
        store.data = data
        store.prune()
        store.read_failed = store.write_failed = False
    elif name == "memory_book":
        store.data = data
        store.error = ""
        store.retry_after = 0
        store.read_failed = False
    else:
        store.snapshot = companion._decode_snapshot(data)
        store.recovered_from_corrupt = False
    raw = json.dumps(data, ensure_ascii=False).encode("utf8")
    atomic_write(store.path, raw)
    require(original(store.path) == raw)


def undo(store, previous):
    raw, fields = previous
    vars(store).update(fields)
    if original(store.path) != raw:
        if raw is None:
            store.path.unlink(missing_ok=True)
        else:
            atomic_write(store.path, raw)
    require(original(store.path) == raw)


class RestoreError(Exception):
    pass


class Preview:
    def __init__(self, dialog, raw):
        self.dialog = dialog
        self._raw = bytes(raw)
        self.names = tuple(decode(self._raw)["sections"])
        dialog.set_recorder(None)
        self.before = snapshot(dialog.controls, self.names)

    def confirm(self):
        d = self.dialog
        if d._restoring_backup:
            raise RestoreError("正在恢复，请勿重复操作")
        d._restoring_backup = True
        try:
            d.set_recorder(None)
            c = d.controls
            c.focus_session.advance()
            sections = decode(self._raw)["sections"]
            before = snapshot(c, sections)
            if self.before != before:
                raise RestoreError("本地记录已变化，请重新预览")
            self.apply(c, sections, before)
            try:
                d.refresh_restored(sections)
            except Exception as exc:
                raise RestoreError("数据已写入，但界面刷新失败，请重启应用") from exc
        finally:
            d._restoring_backup = False

    def apply(self, c, sections, before):
        from wardrobe import checked_pack, RESOURCE_ERRORS, wear
        prefs = c.preferences
        data = sections.get("preferences")
        old = prefs.options
        if data:
            try:
                checked_pack(c.pet, data["costume"])
            except RESOURCE_ERRORS as exc:
                raise RestoreError("目标造型资源不可用") from exc
        rollback = []
        manager = c.hotkeys
        try:
            if data:
                keys = data["hotkeys_enabled"], data["hotkeys"]
                if manager and keys != (prefs.hotkeys_enabled, prefs.hotkeys):
                    saved = manager.snapshot()
                    rollback.append(("热键", lambda: require(not manager.restore(saved))))
                    error = manager.apply(*keys, startup=True)
                    if error and (not manager.errors or any(
                            v != ("bind", 1409) for v in manager.errors.values())):
                        raise RestoreError("热键注册或注销失败")
                rollback.append(("偏好", lambda: require(prefs.restore_full(before["preferences"]))))
                save_options(c, data)
            for name, store in stores(c).items():
                if name in sections:
                    rollback.append((LABELS[name], lambda s=store, n=name: undo(s, before[n])))
                    write_section(store, name, sections[name])
            if data:
                rollback.append(("造型", lambda: require(wear(c.pet, old.costume, old.match_colors))))
                require(wear(c.pet, data["costume"], data["match_colors"]))
        except Exception as exc:
            failures = []
            for label, callback in reversed(rollback):
                try:
                    callback()
                except Exception:
                    failures.append(label)
            self.dialog.update_status()
            if failures:
                raise RestoreError("恢复失败，以下项目回滚失败：" + "、".join(failures)) from exc
            raise RestoreError("恢复失败，已还原本次更改") from exc

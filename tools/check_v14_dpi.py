"""Verify V1.4 CompanionDialog and ResetConfirmDialog at 100%, 125%, and 150% DPI scaling."""
from dataclasses import replace
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _audit_dialog(dialog, label: str, issues: list[str]) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel, QPushButton

    bounds = dialog.rect().adjusted(-2, -2, 2, 2)
    for cls in (QPushButton, QLabel):
        for w in dialog.findChildren(cls):
            if not w.isVisible():
                continue
            tl = w.mapTo(dialog, QPoint(0, 0))
            br = w.mapTo(dialog, QPoint(w.width() - 1, w.height() - 1))
            if w.width() <= 0 or w.height() <= 0:
                issues.append(f"{label}: zero-size {cls.__name__} '{w.objectName()}'")
                continue
            if not bounds.contains(tl) or not bounds.contains(br):
                issues.append(
                    f"{label}: clipped {cls.__name__} '{w.objectName() or w.text()[:16]}' "
                    f"({tl.x()},{tl.y()})-({br.x()},{br.y()}) outside {dialog.width()}x{dialog.height()}"
                )
            if isinstance(w, QPushButton):
                text = w.text().strip()
                if text and "\n" not in text:
                    need = w.fontMetrics().horizontalAdvance(text)
                    if w.width() + 2 < need:
                        issues.append(f"{label}: truncated button '{text}' ({w.width()} < {need})")


def _sample_snapshots():
    from companion_state import CompanionSnapshot

    early = CompanionSnapshot(
        first_met_date="2026-12-18",
        active_days=("2026-12-18", "2026-12-19"),
        total_points=22,
        daily_points_date="2026-12-19",
        daily_points_earned=10,
        interactions={"tap": 4, "manual": 2, "quota": 2, "peek": 1, "chat": 1},
        milestones={"first_met": "2026-12-18"},
    )
    mid_days = tuple(f"2026-12-{d:02d}" for d in range(8, 20))
    mid = CompanionSnapshot(
        first_met_date="2026-12-08",
        active_days=mid_days,
        total_points=148,
        daily_points_date="2026-12-19",
        daily_points_earned=14,
        interactions={"tap": 26, "manual": 9, "quota": 14, "peek": 7, "chat": 3},
        milestones={
            "first_met": "2026-12-08",
            "week_together": "2026-12-14",
            "gentle_pats": "2026-12-17",
            "star_gazer": "2026-12-18",
        },
    )
    max_days = tuple(f"2026-10-{d:02d}" for d in range(29, 32)) + tuple(
        f"2026-11-{d:02d}" for d in range(1, 31)
    ) + tuple(f"2026-12-{d:02d}" for d in range(1, 20))
    max_snap = CompanionSnapshot(
        first_met_date="2026-10-29",
        active_days=max_days,
        total_points=612,
        daily_points_date="2026-12-19",
        daily_points_earned=12,
        interactions={"tap": 84, "manual": 31, "quota": 46, "peek": 22, "chat": 19},
        milestones={
            "first_met": "2026-10-29",
            "week_together": "2026-11-04",
            "month_together": "2026-11-27",
            "gentle_pats": "2026-11-09",
            "star_gazer": "2026-11-06",
            "chat_confidant": "2026-11-12",
        },
    )
    return {"early": early, "mid": mid, "max": max_snap}


def run_child(pack_dir: Path, output_dir: Path, scale: str) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from chat_dialog import ChatDialog
    from desktop_controls import SettingsDialog
    from companion_personal import ReactionBubble
    from companion_dialog import CompanionDialog, ResetConfirmDialog
    from companion_personal import NamesDialog, Names, Personalization
    from motion import MotionPack
    from pet_preferences import Preferences
    from pet_v01 import Pet
    from transitions import PoseEntries

    def wait(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    app = QApplication([])
    if app.platformName() == "offscreen" and sys.platform == "win32":
        from PySide6.QtGui import QFontDatabase
        for font in ("msyh.ttc", "msyhbd.ttc"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / font))
    app.setQuitOnLastWindowClosed(False)
    issues: list[str] = []
    sidecar = pack_dir / "pose-transitions.json"
    entries = PoseEntries(pack_dir / "index.json", sidecar if sidecar.is_file() else None)
    snapshots = _sample_snapshots()

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        prefs = Preferences(root / "settings.ini")
        pet = Pet(MotionPack(pack_dir), entries=entries, preferences=prefs)
        if pet.controls:
            pet.controls.fullscreen_timer.stop()
        try:
            dialog = CompanionDialog(pet)
            dialog.calendar.today = lambda: date(2026, 12, 19)
            for theme in ("dark", "light"):
                prefs.options = replace(prefs.options, theme=theme)
                for stage_key, snap in snapshots.items():
                    pet.companion.snapshot = snap
                    dialog.apply_theme(theme)
                    dialog.refresh()
                    dialog.show()
                    wait(40)
                    initial_size = dialog.size()
                    for page in (0, 1):
                        dialog.tabs.setCurrentIndex(page)
                        wait(40)
                        label = f"companion-{stage_key}-{theme}-page{page}@{scale}"
                        _audit_dialog(dialog, label, issues)
                        if dialog.size() != initial_size:
                            issues.append(f"{label}: size changed on tab switch")
                        if page:
                            calendar = dialog.calendar
                            for field in [*calendar.weekdays, *calendar.cells, calendar.summary]:
                                if (not field.isVisible() or not calendar.rect().contains(field.geometry())
                                        or field.width() < field.fontMetrics().horizontalAdvance(field.text())):
                                    issues.append(f"{label}: calendar text clipped {field.text()}")
                        if scale == "1.5" and stage_key == "mid":
                            name = "calendar" if page else "companion"
                            assert dialog.grab().save(str(output_dir / f"dpi-150-{name}-{theme}.png"))
                    dialog.tabs.setCurrentIndex(0)
                pet.last_reaction = ("tap", 84, ())
                for names in (Names("小紫", "阿星"), Names("紫" * 12, "星" * 12)):
                    pet.personal.names = names
                    dialog.refresh()
                    wait(40)
                    _audit_dialog(dialog, f"personal-{theme}@{scale}", issues)
                    if dialog.stage_title.text() != names.pet or names.owner not in dialog.stage_note.text():
                        issues.append(f"missing personal names at {scale}")
                    if scale == "1.25" and names.pet == "小紫":
                        assert dialog.grab().save(str(output_dir / f"personal-{theme}.png"))
                pet.companion.snapshot = replace(
                    snap, first_met_date="2025-12-19",
                    milestones={**snap.milestones, "first_met": "2025-12-19"},
                    active_days=("2025-12-19", *snap.active_days),
                )
                dialog.refresh()
                wait(40)
                assert "周年" in dialog.blessing.text()
                _audit_dialog(dialog, f"anniversary-{theme}@{scale}", issues)
                pet.personal.names = Names("小紫", "阿星")
                dialog.refresh()
                wait(40)
                if scale == "1.25":
                    assert dialog.grab().save(str(output_dir / f"anniversary-{theme}.png"))
                pet.personal.names = Names()
                pet.last_reaction = None
                dialog.hide()

                local = Personalization(None)
                local.save(Names("小紫", "阿星", True))
                editor = NamesDialog(dialog, local, "默契搭档", theme)
                editor.show()
                wait(40)
                _audit_dialog(editor, f"names-{theme}@{scale}", issues)
                if scale == "1.25":
                    assert editor.grab().save(str(output_dir / f"names-{theme}.png"))
                editor.pet_name.setText("小" * 12)
                editor.owner_name.setText("星" * 12)
                wait(40)
                _audit_dialog(editor, f"long-names-{theme}@{scale}", issues)
                if editor.sample.height() < editor.sample.heightForWidth(editor.sample.width()):
                    issues.append(f"clipped preview at {scale}")
                editor.reject()
                editor.deleteLater()
                confirm = ResetConfirmDialog(None, theme=theme)
                confirm.show()
                wait(40)
                _audit_dialog(confirm, f"reset-{theme}@{scale}", issues)
                confirm.close()
                confirm.deleteLater()

                settings = SettingsDialog(pet.controls)
                settings.open_current()
                for page in range(settings.tabs.count()):
                    settings.tabs.setCurrentIndex(page)
                    wait(40)
                    _audit_dialog(settings, f"settings-{page}-{theme}@{scale}", issues)
                    if scale == "1.25":
                        assert settings.grab().save(str(output_dir / f"settings-{page}-{theme}.png"))
                settings.close()
                chat = ChatDialog(pet)
                chat.show()
                wait(40)
                _audit_dialog(chat, f"connection-{theme}@{scale}", issues)
                chat.url.setText("https://example.invalid/v1")
                chat.model.setText("preview")
                chat.set_connection_expanded(False)
                chat.history = [
                    {"role": "user", "content": "今天写了好多代码，有点累了。"},
                    {"role": "assistant", "content": "那就歇一小会儿吧。\n喝口水，看看窗外，我在这儿等你。"},
                    {"role": "user", "content": "好呀，等会儿继续。"},
                    {"role": "assistant", "content": "好，等你回来。"},
                ]
                chat.render_transcript()
                chat._set_status("已收到回复")
                wait(40)
                _audit_dialog(chat, f"chat-{theme}@{scale}", issues)
                if scale == "1.25":
                    assert chat.grab().save(str(output_dir / f"chat-{theme}.png"))
                chat.history = [{"role": "assistant", "content": "<b>测试</b>" + "W" * 200}]
                chat.render_transcript()
                wait(40)
                assert "<b>测试</b>" in chat.transcript.toPlainText()
                assert not chat.transcript.horizontalScrollBar().maximum()
                chat.close()
                bubble = ReactionBubble(pet)
                bubble.present("阿星，点亮了「七日同行」！", theme, important=True)
                wait(40)
                if scale == "1.25":
                    assert bubble.grab().toImage().pixelColor(12, 12).alpha() == 255
                    assert bubble.grab().save(str(output_dir / f"bubble-{theme}.png"))
                bubble.present("星" * 12 + "，陪了这么久，还是喜欢这声招呼。", theme, important=True)
                wait(40)
                assert bubble.height() >= bubble.heightForWidth(bubble.width())
                bubble.close()
            dialog.close()
        finally:
            pet.close()

    report = {"scale": scale, "issues": issues, "status": "passed" if not issues else "failed"}
    (output_dir / f"dpi-{scale}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if issues:
        raise SystemExit("\n".join(issues))


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "--child":
        run_child(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
        return
    pack_dir, output_dir = Path(sys.argv[1]), Path(sys.argv[2])
    output_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    for scale in ("1.0", "1.25", "1.5"):
        env = {
            **os.environ,
            "QT_AUTO_SCREEN_SCALE_FACTOR": "0",
            "QT_ENABLE_HIGHDPI_SCALING": "1",
            "QT_SCALE_FACTOR": scale,
        }
        proc = subprocess.run(
            [sys.executable, __file__, "--child", str(pack_dir), str(output_dir), scale],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise SystemExit(f"DPI {scale} failed:\n{proc.stdout}\n{proc.stderr}")
        results[scale] = json.loads((output_dir / f"dpi-{scale}.json").read_text("utf-8"))
    (output_dir / "dpi-scaling.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print("PASS: 100%, 125%, 150% scaling zero truncation/clipping across companion, settings, chat and bubble previews")


if __name__ == "__main__":
    main()

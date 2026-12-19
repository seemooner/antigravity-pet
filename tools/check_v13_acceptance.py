"""Verify V1.3 dialogs at 100%, 125%, and 150% Qt DPI scale factors for zero clipping/truncation.

Uses synthetic fixtures only; never touches user profiles or real conversations.
"""
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _synthetic_token_data():
    today = date.today()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    daily = {
        days[0].isoformat(): {"count": 14, "input": 18400, "output": 3200, "cache_read": 6400, "cache_write": 0},
        days[2].isoformat(): {"count": 19, "input": 26100, "output": 4850, "cache_read": 9200, "cache_write": 1500},
        days[4].isoformat(): {"count": 22, "input": 31800, "output": 6120, "cache_read": 0, "cache_write": 800},
        days[6].isoformat(): {"count": 9, "input": 12600, "output": 2380, "cache_read": 0, "cache_write": 0},
    }
    return {
        "scope": "local_app_estimate",
        "files": 4,
        "read": 4,
        "failed": 0,
        "unique": 64,
        "repeated_id": 1,
        "copied_events": 0,
        "conflicting_ids": 0,
        "ambiguous_events": 0,
        "unusable": 0,
        "input": sum(d["input"] for d in daily.values()),
        "output": sum(d["output"] for d in daily.values()),
        "cache_read": sum(d["cache_read"] for d in daily.values()),
        "cache_write": sum(d["cache_write"] for d in daily.values()),
        "daily": daily,
        "undated": {"count": 0},
        "scanned_at": f"{today.isoformat()}T12:00:00",
    }


def _audit_dialog(dialog, label: str, issues: list[str]) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QTabBar

    bounds = dialog.rect().adjusted(-2, -2, 2, 2)
    for cls in (QPushButton, QCheckBox, QComboBox, QLineEdit, QLabel):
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
            if isinstance(w, (QPushButton, QCheckBox)):
                text = w.text().strip()
                if text and "\n" not in text:
                    need = w.fontMetrics().horizontalAdvance(text)
                    if w.width() + 2 < need:
                        issues.append(f"{label}: truncated {cls.__name__} '{text}' ({w.width()} < {need})")

    for bar in dialog.findChildren(QTabBar):
        if not bar.isVisible():
            continue
        for i in range(bar.count()):
            text = bar.tabText(i)
            need = bar.fontMetrics().horizontalAdvance(text)
            got = bar.tabRect(i).width()
            if got + 2 < need:
                issues.append(f"{label}: truncated tab '{text}' ({got} < {need})")


def run_child(pack_dir: Path, output_dir: Path, scale: str) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from chat_dialog import ChatDialog
    from motion import MotionPack
    from pet_preferences import Preferences
    from pet_v01 import Pet
    from quota_contract import Bucket
    from quota_history import QuotaSnapshot, append_snapshot
    from token_panel import TokenDialog
    from transitions import PoseEntries

    def wait(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    issues: list[str] = []
    sidecar = pack_dir / "pose-transitions.json"
    entries = PoseEntries(pack_dir / "index.json", sidecar if sidecar.is_file() else None)
    now = datetime.now(UTC)

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        history = root / "quota-history.json"
        for days_ago, g5, gw in ((3, 0.72, 0.88), (2, 0.58, 0.83), (1, 0.81, 0.79)):
            stamp = now - timedelta(days=days_ago)
            append_snapshot(
                history,
                QuotaSnapshot(
                    stamp,
                    {
                        "Gemini Models": (
                            Bucket("5h", g5, stamp + timedelta(hours=3)),
                            Bucket("weekly", gw, stamp + timedelta(days=4)),
                        )
                    },
                ),
            )
        prefs = Preferences(root / "settings.ini")
        pet = Pet(MotionPack(pack_dir), entries=entries, live_quota=True, history_path=history, preferences=prefs)
        if pet.controls:
            pet.controls.fullscreen_timer.stop()
        try:
            with patch.object(pet.quota_client, "_launch"):
                settings = pet.controls.settings
                quota = pet.quota_ui
                tokens = TokenDialog(pet)
                tokens.folder = root / "no-user-data"
                tokens.loaded(_synthetic_token_data())
                chat = ChatDialog(pet)

                for theme in ("dark", "light"):
                    prefs.options = replace(prefs.options, theme=theme)
                    settings.open_current()
                    for tab_idx in range(3):
                        settings.tabs.setCurrentIndex(tab_idx)
                        settings.adjustSize()
                        wait(40)
                        _audit_dialog(settings, f"settings[{tab_idx}]-{theme}@{scale}", issues)
                        if scale == "1.5" and theme == "dark" and tab_idx == 0:
                            assert settings.grab().save(str(output_dir / "dpi-150-settings-dark.png"))
                    settings.hide()

                    quota.set_theme(theme)
                    pet.quota_client.state.status = "fresh"
                    pet.quota_client.state.updated_at = now - timedelta(seconds=20)
                    pet.quota_client.state.groups = {
                        "Gemini Models": (
                            Bucket("5h", 0.72, now + timedelta(hours=3)),
                            Bucket("weekly", 0.81, now + timedelta(days=4)),
                        )
                    }
                    pet.quota_client.changed.emit()
                    quota.open()
                    wait(40)
                    _audit_dialog(quota.detail, f"quota-{theme}@{scale}", issues)
                    if scale == "1.5" and theme == "dark":
                        assert quota.detail.grab().save(str(output_dir / "dpi-150-quota-dark.png"))
                    quota.detail.hide()

                    tokens._apply_theme(theme)
                    tokens.refresh_table()
                    tokens.show()
                    tokens.setFocus()
                    wait(40)
                    _audit_dialog(tokens, f"token-{theme}@{scale}", issues)
                    if scale == "1.5" and theme == "dark":
                        assert tokens.grab().save(str(output_dir / "dpi-150-token-dark.png"))
                    tokens.hide()

                    chat.url.setText("")
                    chat.model.setText("")
                    chat.open_current()
                    wait(40)
                    _audit_dialog(chat, f"chat-expanded-{theme}@{scale}", issues)
                    chat.url.setText("https://example.invalid/v1")
                    chat.model.setText("gemini")
                    chat.history = [
                        {"role": "user", "content": "检查 150% 缩放布局"},
                        {"role": "assistant", "content": "好的，已按当前缩放比例完成排版。"},
                    ]
                    chat.open_current()
                    chat._set_status("已回复")
                    wait(40)
                    _audit_dialog(chat, f"chat-collapsed-{theme}@{scale}", issues)
                    if scale == "1.5" and theme == "dark":
                        assert chat.grab().save(str(output_dir / "dpi-150-chat-dark.png"))
                    chat.hide()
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
    print("PASS: 100%, 125%, 150% scaling zero truncation/clipping across all 4 windows")


if __name__ == "__main__":
    main()

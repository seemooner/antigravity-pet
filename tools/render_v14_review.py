"""Render isolated V1.4 dual-theme CompanionDialog review screenshots and comparison HTML."""
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMenu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from companion_dialog import CompanionDialog, ResetConfirmDialog
from companion_state import CompanionSnapshot
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from transitions import PoseEntries


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def grab_widget(widget, path: Path, *, focus_self: bool = True) -> None:
    if widget.layout():
        widget.layout().activate()
    widget.resize(widget.width(), widget.sizeHint().height())
    widget.show()
    if focus_self:
        widget.setFocus()
    widget.raise_()
    wait(60)
    assert widget.grab().save(str(path)), f"failed to save {path}"


def grab_menu(menu: QMenu, path: Path) -> None:
    menu.ensurePolished()
    menu.resize(menu.sizeHint())
    wait(40)
    assert menu.grab().save(str(path)), f"failed to save {path}"


def _sample_snapshots() -> dict[str, CompanionSnapshot]:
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


def render_all(pack_dir: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    sidecar = pack_dir / "pose-transitions.json"
    entries = PoseEntries(pack_dir / "index.json", sidecar if sidecar.is_file() else None)
    snapshots = _sample_snapshots()

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        prefs = Preferences(root / "settings.ini")
        pet = Pet(MotionPack(pack_dir), entries=entries, preferences=prefs)
        if pet.controls:
            pet.controls.fullscreen_timer.stop()
        pet.show()
        wait(40)
        try:
            dialog = CompanionDialog(pet)
            for theme in ("dark", "light"):
                prefs.options = replace(prefs.options, theme=theme)
                for stage_key, snap in snapshots.items():
                    pet.companion.snapshot = snap
                    pet.companion.recovered_from_corrupt = False
                    dialog.apply_theme(theme)
                    dialog.refresh()
                    grab_widget(dialog, output_dir / f"companion-{stage_key}-{theme}.png")
                dialog.hide()

                confirm = ResetConfirmDialog(None, theme=theme)
                grab_widget(confirm, output_dir / f"companion-reset-{theme}.png", focus_self=False)
                confirm.close()
                confirm.deleteLater()

                menu = QMenu()
                pet.populate_menu(menu, from_tray=False)
                grab_menu(menu, output_dir / f"menu-{theme}.png")
                menu.close()
                menu.deleteLater()
            dialog.close()
        finally:
            pet.close()

    html = """<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Antigravity Pet V1.4 陪伴纪念实机对照</title>
<style>
*{box-sizing:border-box}
body{margin:auto;padding:32px 4vw 64px;max-width:1280px;background:#16121e;color:#f3eef9;font:14px/1.6 "Microsoft YaHei UI","Segoe UI",sans-serif}
h1{font-size:26px;margin:0 0 8px}
h2{font-size:18px;margin:28px 0 12px;color:#ded5ea}
p{color:#b9adc8;margin:0 0 16px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:20px}
figure{margin:0}
figcaption{font-size:13px;font-weight:600;margin-bottom:8px;color:#ded5ea}
.stage{background:#221c2d;border:1px solid #3f364e;border-radius:12px;padding:20px;display:grid;place-items:center;min-height:220px}
img{max-width:100%;display:block;border-radius:8px;box-shadow:0 8px 24px #0b081266}
@media(max-width:860px){.grid{grid-template-columns:1fr}}
</style>
<h1>Antigravity Pet · V1.4 轻养成与陪伴纪念实机对照</h1>
<p>以下截图均由原生 Windows Qt 窗口使用隔离临时配置与示例数据渲染，未读取真实账户或影响运行中的观察程序。</p>

<h2>1. 阶段 1 · 初遇伙伴（2 天 / 1 枚徽章）</h2>
<div class="grid">
  <figure><figcaption>夜紫主题</figcaption><div class="stage"><img src="companion-early-dark.png" alt="初遇伙伴 深色"></div></figure>
  <figure><figcaption>浅薰衣草主题</figcaption><div class="stage"><img src="companion-early-light.png" alt="初遇伙伴 浅色"></div></figure>
</div>

<h2>2. 阶段 3 · 默契搭档（12 天 / 4 枚徽章）</h2>
<div class="grid">
  <figure><figcaption>夜紫主题</figcaption><div class="stage"><img src="companion-mid-dark.png" alt="默契搭档 深色"></div></figure>
  <figure><figcaption>浅薰衣草主题</figcaption><div class="stage"><img src="companion-mid-light.png" alt="默契搭档 浅色"></div></figure>
</div>

<h2>3. 阶段 5 · 常伴星辰（52 天 / 6 枚全亮）</h2>
<div class="grid">
  <figure><figcaption>夜紫主题</figcaption><div class="stage"><img src="companion-max-dark.png" alt="常伴星辰 深色"></div></figure>
  <figure><figcaption>浅薰衣草主题</figcaption><div class="stage"><img src="companion-max-light.png" alt="常伴星辰 浅色"></div></figure>
</div>

<h2>4. 重置确认弹窗（默认聚焦取消）</h2>
<div class="grid">
  <figure><figcaption>夜紫主题</figcaption><div class="stage"><img src="companion-reset-dark.png" alt="重置确认 深色"></div></figure>
  <figure><figcaption>浅薰衣草主题</figcaption><div class="stage"><img src="companion-reset-light.png" alt="重置确认 浅色"></div></figure>
</div>

<h2>5. 统一右键 / 托盘菜单（新增「陪伴纪念」）</h2>
<div class="grid">
  <figure><figcaption>夜紫菜单</figcaption><div class="stage"><img src="menu-dark.png" alt="夜紫菜单"></div></figure>
  <figure><figcaption>浅薰衣草菜单</figcaption><div class="stage"><img src="menu-light.png" alt="浅薰衣草菜单"></div></figure>
</div>
</html>
"""
    (output_dir / "v14-compare.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == "windows", f"expected windows platform, got {app.platformName()}"
    pack_arg, out_arg = map(Path, sys.argv[1:3])
    render_all(pack_arg, out_arg)
    print(f"PASS: rendered V1.4 review screenshots and HTML to {out_arg}")

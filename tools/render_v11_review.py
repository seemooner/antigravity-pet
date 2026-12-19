"""Render V1.1 Settings, Quota Astrolabe, and Menu screenshots in Dark/Light themes.

Uses an isolated temp profile and fixture data only; never reads accounts or personal data.
"""
from datetime import UTC, datetime, timedelta
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMenu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from quota_contract import Bucket
from quota_history import QuotaSnapshot, append_snapshot
from transitions import PoseEntries


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def grab_widget(widget, path: Path) -> None:
    widget.adjustSize()
    widget.ensurePolished()
    wait(60)
    assert widget.grab().save(str(path)), f"Failed to save {path}"


def grab_menu(menu: QMenu, path: Path) -> None:
    menu.ensurePolished()
    size = menu.sizeHint()
    menu.resize(size)
    wait(40)
    pixmap = menu.grab()
    pixmap.save(str(path))
    assert path.is_file(), f"Failed to save {path}"


def render_all(pack_dir: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    sidecar = pack_dir / "pose-transitions.json"
    entries = PoseEntries(pack_dir / "index.json", sidecar if sidecar.is_file() else None)
    now = datetime.now(UTC)

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        history = root / "quota-history.json"
        for days_ago, samples in (
            (5, [(0, 0.94, 0.95), (3, 0.86, 0.93)]),
            (4, [(0, 0.80, 0.90), (2, 0.68, 0.88)]),
            (3, [(0, 0.62, 0.84), (3, 0.49, 0.82)]),
            (2, [(0, 0.74, 0.79), (2, 0.58, 0.77)]),
            (1, [(0, 0.82, 0.75), (3, 0.66, 0.74)]),
        ):
            for offset_h, g5, gw in samples:
                stamp = now - timedelta(days=days_ago, hours=offset_h)
                append_snapshot(
                    history,
                    QuotaSnapshot(
                        stamp,
                        {
                            "Gemini Models": (
                                Bucket("5h", g5, stamp + timedelta(hours=4)),
                                Bucket("weekly", gw, stamp + timedelta(days=5)),
                            ),
                            "Claude / GPT": (
                                Bucket("5h", max(0.18, g5 - 0.16), stamp + timedelta(hours=3)),
                                Bucket("weekly", max(0.32, gw - 0.12), stamp + timedelta(days=4)),
                            ),
                        },
                    ),
                )
        fresh_stamp = now - timedelta(seconds=30)
        stale_stamp = now - timedelta(minutes=42)
        prefs = Preferences(root / "settings.ini")
        pet = Pet(
            MotionPack(pack_dir),
            entries=entries,
            live_quota=True,
            history_path=history,
            preferences=prefs,
        )
        if pet.controls:
            pet.controls.fullscreen_timer.stop()
        try:
            with patch.object(pet.quota_client, "_launch"):
                pet.move(100, 100)
                pet.show()
                wait(150)

                settings = pet.controls.settings
                panel = pet.quota_ui
                client = pet.quota_client

                for theme in ("dark", "light"):
                    # Settings shots
                    prefs.options = prefs.options.__class__(**{**prefs.options.__dict__, "theme": theme})
                    settings.open_current()
                    settings.tabs.setCurrentIndex(0)
                    grab_widget(settings, output_dir / f"settings-{theme}.png")
                    settings.tabs.setCurrentIndex(1)
                    grab_widget(settings, output_dir / f"settings-system-{theme}.png")
                    settings.tabs.setCurrentIndex(2)
                    grab_widget(settings, output_dir / f"settings-migration-{theme}.png")
                    settings.hide()

                    # Quota fresh shot
                    panel.set_theme(theme)
                    client.state.status = "fresh"
                    client.state.updated_at = fresh_stamp
                    client.state.groups = {
                        "Gemini Models": (
                            Bucket("5h", 0.72, fresh_stamp + timedelta(hours=3, minutes=40)),
                            Bucket("weekly", 0.81, fresh_stamp + timedelta(days=4, hours=12)),
                        ),
                        "Claude / GPT": (
                            Bucket("5h", 0.48, fresh_stamp + timedelta(hours=2, minutes=15)),
                            Bucket("weekly", 0.64, fresh_stamp + timedelta(days=3, hours=18)),
                        ),
                    }
                    panel.preferred_group = "Gemini Models"
                    client.changed.emit()
                    panel.open()
                    grab_widget(panel.detail, output_dir / f"quota-{theme}-fresh.png")

                    # Quota stale/cached timeout-retained shot
                    client.state.status = "timeout"
                    client.state.updated_at = stale_stamp
                    client.changed.emit()
                    grab_widget(panel.detail, output_dir / f"quota-{theme}-stale.png")
                    panel.detail.hide()

                    # Unified menu shot (no exec() blocking)
                    menu = QMenu()
                    pet.populate_menu(menu, from_tray=False)
                    grab_menu(menu, output_dir / f"menu-{theme}.png")
                    menu.close()
        finally:
            pet.close()

    # Optionally copy V1.0.1 baseline settings shots for side-by-side comparison.
    baseline_dir = Path(__file__).resolve().parents[3] / "交接" / "Antigravity-V1.0.1-规划"
    has_baseline = False
    for name in ("settings-dark.png", "settings-light.png"):
        src = baseline_dir / name
        if src.is_file():
            shutil.copy2(src, output_dir / f"v101-{name}")
            has_baseline = True

    settings_dark_left = (
        '<figure><figcaption>V1.0.1 现状 · 夜紫</figcaption><div class="stage"><img src="v101-settings-dark.png" alt="V1.0.1 设置深色"></div></figure>'
        if has_baseline else
        '<figure><figcaption>V1.1 设置 · 夜紫（系统页）</figcaption><div class="stage"><img src="settings-system-dark.png" alt="V1.1 设置系统"></div></figure>'
    )
    settings_light_left = (
        '<figure><figcaption>V1.0.1 现状 · 浅薰衣草</figcaption><div class="stage"><img src="v101-settings-light.png" alt="V1.0.1 设置浅色"></div></figure>'
        if has_baseline else
        '<figure><figcaption>V1.1 设置 · 夜紫（数据迁移页）</figcaption><div class="stage"><img src="settings-migration-dark.png" alt="V1.1 数据迁移"></div></figure>'
    )

    html = f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Antigravity Pet V1.1 界面基础实机对照</title>
<style>
*{{box-sizing:border-box}}
body{{margin:auto;padding:32px 4vw 64px;max-width:1280px;background:#f5f3f7;color:#261e33;font:14px/1.6 "Microsoft YaHei UI","Segoe UI",sans-serif}}
h1{{font-size:28px;margin:0 0 8px}}
h2{{font-size:20px;margin:32px 0 12px}}
p,small{{color:#635574;margin:0 0 12px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:20px}}
figure{{margin:0}}
figcaption{{font-size:13px;font-weight:600;margin-bottom:8px;color:#433654}}
.stage{{background:#ebe7f0;border:1px solid #d5cde0;border-radius:12px;padding:20px;display:grid;place-items:center;min-height:260px}}
img{{max-width:100%;display:block;border-radius:8px;box-shadow:0 8px 24px #1d142a1a}}
@media(max-width:860px){{.grid{{grid-template-columns:1fr}}}}
</style>
<h1>Antigravity Pet · V1.1 界面基础实机对照</h1>
<p>以下截图全部由原生 Windows Qt 窗口以隔离临时配置与示例数据渲染，未读取真实账户或运行 Token 扫描。</p>

<h2>1. 桌宠设置（夜紫 / 浅薰衣草）</h2>
<div class="grid">
  {settings_dark_left}
  <figure><figcaption>V1.1 实机 · 夜紫（外观与行为）</figcaption><div class="stage"><img src="settings-dark.png" alt="V1.1 设置深色"></div></figure>
</div>
<div class="grid">
  {settings_light_left}
  <figure><figcaption>V1.1 实机 · 浅薰衣草（外观与行为）</figcaption><div class="stage"><img src="settings-light.png" alt="V1.1 设置浅色"></div></figure>
</div>
<div class="grid">
  <figure><figcaption>V1.1 实机 · 系统页（夜紫 / 浅薰衣草）</figcaption><div class="stage"><img src="settings-system-dark.png" alt="V1.1 设置系统页深色"></div></figure>
  <figure><figcaption>V1.1 实机 · 系统页（浅薰衣草）</figcaption><div class="stage"><img src="settings-system-light.png" alt="V1.1 设置系统页浅色"></div></figure>
</div>
<div class="grid">
  <figure><figcaption>V1.1 实机 · 数据迁移页（夜紫）</figcaption><div class="stage"><img src="settings-migration-dark.png" alt="V1.1 数据迁移页深色"></div></figure>
  <figure><figcaption>V1.1 实机 · 数据迁移页（浅薰衣草）</figcaption><div class="stage"><img src="settings-migration-light.png" alt="V1.1 数据迁移页浅色"></div></figure>
</div>

<h2>2. 额度星盘（实时最新 vs. 缓存 / 刷新超时）</h2>
<div class="grid">
  <figure><figcaption>V1.1 实机 · 夜紫（实时最新）</figcaption><div class="stage"><img src="quota-dark-fresh.png" alt="额度星盘深色最新"></div></figure>
  <figure><figcaption>V1.1 实机 · 夜紫（缓存 · 刷新异常）</figcaption><div class="stage"><img src="quota-dark-stale.png" alt="额度星盘深色缓存"></div></figure>
</div>
<div class="grid">
  <figure><figcaption>V1.1 实机 · 浅薰衣草（实时最新）</figcaption><div class="stage"><img src="quota-light-fresh.png" alt="额度星盘浅色最新"></div></figure>
  <figure><figcaption>V1.1 实机 · 浅薰衣草（缓存 · 刷新异常）</figcaption><div class="stage"><img src="quota-light-stale.png" alt="额度星盘浅色缓存"></div></figure>
</div>

<h2>3. 统一托盘与右键菜单</h2>
<div class="grid">
  <figure><figcaption>V1.1 实机 · 夜紫菜单</figcaption><div class="stage"><img src="menu-dark.png" alt="夜紫菜单"></div></figure>
  <figure><figcaption>V1.1 实机 · 浅薰衣草菜单</figcaption><div class="stage"><img src="menu-light.png" alt="浅薰衣草菜单"></div></figure>
</div>
</html>
"""
    (output_dir / "v11-compare.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == "windows", f"expected windows platform, got {app.platformName()}"
    pack_arg, out_arg = map(Path, sys.argv[1:3])
    render_all(pack_arg, out_arg)
    print(f"PASS: rendered V1.1 review screenshots and HTML to {out_arg}")

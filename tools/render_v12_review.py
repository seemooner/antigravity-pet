"""Render V1.2 Token Statistics and Chat Dialog screenshots in Dark/Light themes.

Uses synthetic fixtures only; never scans user conversations or reads API keys.
"""
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chat_dialog import ChatDialog
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from token_panel import TokenDialog
from transitions import PoseEntries


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def grab_widget(widget, path: Path) -> None:
    widget.ensurePolished()
    wait(60)
    assert widget.grab().save(str(path)), f"Failed to save {path}"


def synthetic_data():
    today = date.today()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    # Mix positive counts, an observed zero cache_read day, and 2 unobserved blank days.
    daily = {
        days[0].isoformat(): {"count": 14, "input": 18400, "output": 3200, "cache_read": 6400, "cache_write": 0},
        days[1].isoformat(): {"count": 19, "input": 26100, "output": 4850, "cache_read": 9200, "cache_write": 1500},
        days[3].isoformat(): {"count": 22, "input": 31800, "output": 6120, "cache_read": 0, "cache_write": 800},
        days[4].isoformat(): {"count": 29, "input": 39500, "output": 7400, "cache_read": 15800, "cache_write": 2200},
        days[6].isoformat(): {"count": 9, "input": 12600, "output": 2380, "cache_read": 0, "cache_write": 0},
    }
    return {
        "scope": "local_app_estimate",
        "files": 12,
        "read": 12,
        "failed": 0,
        "unique": 93,
        "repeated_id": 4,
        "copied_events": 2,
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


def render_all(pack_dir: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    sidecar = pack_dir / "pose-transitions.json"
    entries = PoseEntries(pack_dir / "index.json", sidecar if sidecar.is_file() else None)
    data = synthetic_data()

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        prefs = Preferences(root / "settings.ini")
        pet = Pet(MotionPack(pack_dir), entries=entries, live_quota=False, preferences=prefs)
        if pet.controls:
            pet.controls.fullscreen_timer.stop()
        try:
            # 1. Token Statistics captures (synthetic only — never touch ~/.gemini)
            token_dialog = TokenDialog(pet)
            token_dialog.folder = root / "no-user-data"
            token_dialog.loaded(None)
            token_dialog._apply_theme("dark")
            token_dialog.show()
            token_dialog.setFocus()
            grab_widget(token_dialog, output_dir / "token-empty-dark.png")

            token_dialog.loaded(data)
            token_dialog.metric_box.setCurrentIndex(2)  # cache_read shows both "0" and "—"
            token_dialog.span.setCurrentIndex(1)
            for theme in ("dark", "light"):
                token_dialog._apply_theme(theme)
                token_dialog.chart_modes["both"].click()
                token_dialog.refresh_table()
                token_dialog.setFocus()
                grab_widget(token_dialog, output_dir / f"token-{theme}.png")
            token_dialog._apply_theme("dark")
            token_dialog.chart_modes["line"].click()
            token_dialog.setFocus()
            grab_widget(token_dialog, output_dir / "token-line-dark.png")
            token_dialog.hide()

            # 2. Chat Dialog captures
            chat = ChatDialog(pet)
            prefs.options = replace(prefs.options, theme="dark")
            chat.open_current()
            grab_widget(chat, output_dir / "chat-dark-expanded.png")

            chat.url.setText("https://example.invalid/v1")
            chat.model.setText("violet-chat")
            chat.history = [
                {"role": "user", "content": "今天先整理一下测试记录吧。"},
                {"role": "assistant", "content": "好呀，先看昨天的额度刷新记录？有超时点我们单独标出。"},
                {"role": "user", "content": "顺便看看缓存读取是不是正常归零了。"},
                {"role": "assistant", "content": "嗯，已记录为零和未观测到会分开显示，方便一眼排查。"},
            ]
            for theme in ("dark", "light"):
                prefs.options = replace(prefs.options, theme=theme)
                chat.open_current()
                chat._set_status("已回复")
                chat.retry.hide()
                grab_widget(chat, output_dir / f"chat-{theme}-collapsed.png")

            # Retry state capture
            prefs.options = replace(prefs.options, theme="dark")
            chat.open_current()
            chat.input.setText("再帮我确认一下刚才的结果")
            chat.retry.show()
            chat._set_status("等待超时，可重新发送", warn=True)
            grab_widget(chat, output_dir / "chat-dark-retry.png")
            chat.hide()
        finally:
            pet.close()

    # Copy V1.0.1 baselines for side-by-side comparison if available.
    baseline_dir = Path(__file__).resolve().parents[3] / "交接" / "Antigravity-V1.0.1-规划"
    has_token_base = True
    has_chat_base = True
    for name in ("token-dark.png", "token-light.png"):
        src = baseline_dir / name
        if src.is_file():
            shutil.copy2(src, output_dir / f"v101-{name}")
        else:
            has_token_base = False
    for name in ("chat-dark.png", "chat-light.png"):
        src = baseline_dir / name
        if src.is_file():
            shutil.copy2(src, output_dir / f"v101-{name}")
        else:
            has_chat_base = False

    token_dark_left = (
        '<figure><figcaption>V1.0.1 现状 · 夜紫</figcaption><div class="stage"><img src="v101-token-dark.png"></div></figure>'
        if has_token_base else
        '<figure><figcaption>V1.2 空状态 · 夜紫</figcaption><div class="stage"><img src="token-empty-dark.png"></div></figure>'
    )
    token_light_left = (
        '<figure><figcaption>V1.0.1 现状 · 浅薰衣草</figcaption><div class="stage"><img src="v101-token-light.png"></div></figure>'
        if has_token_base else
        '<figure><figcaption>V1.2 空状态 · 夜紫</figcaption><div class="stage"><img src="token-empty-dark.png"></div></figure>'
    )
    chat_dark_left = (
        '<figure><figcaption>V1.0.1 现状 · 夜紫</figcaption><div class="stage"><img src="v101-chat-dark.png"></div></figure>'
        if has_chat_base else
        '<figure><figcaption>V1.2 首次展开连接设置</figcaption><div class="stage"><img src="chat-dark-expanded.png"></div></figure>'
    )
    chat_light_left = (
        '<figure><figcaption>V1.0.1 现状 · 浅薰衣草</figcaption><div class="stage"><img src="v101-chat-light.png"></div></figure>'
        if has_chat_base else
        '<figure><figcaption>V1.2 超时重试态</figcaption><div class="stage"><img src="chat-dark-retry.png"></div></figure>'
    )

    html = f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Antigravity Pet V1.2 统计与闲聊实机对照</title>
<style>
*{{box-sizing:border-box}}
body{{margin:auto;padding:32px 4vw 64px;max-width:1320px;background:#f5f3f7;color:#261e33;font:14px/1.6 "Microsoft YaHei UI","Segoe UI",sans-serif}}
h1{{font-size:28px;margin:0 0 8px}}
h2{{font-size:20px;margin:32px 0 12px}}
p{{color:#635574;margin:0 0 12px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:20px}}
figure{{margin:0}}
figcaption{{font-size:13px;font-weight:600;margin-bottom:8px;color:#433654}}
.stage{{background:#ebe7f0;border:1px solid #d5cde0;border-radius:12px;padding:20px;display:grid;place-items:center;min-height:260px}}
img{{max-width:100%;display:block;border-radius:8px;box-shadow:0 8px 24px #1d142a1a}}
@media(max-width:900px){{.grid{{grid-template-columns:1fr}}}}
</style>
<h1>Antigravity Pet · V1.2 统计与闲聊实机对照</h1>
<p>全部截图由原生 Windows Qt 窗口使用合成样例数据渲染，未扫描真实本机会话或读取 API 密钥。</p>

<h2>1. Token 统计（缓存读取示例：同时呈现 0 与 —）</h2>
<div class="grid">
  {token_dark_left}
  <figure><figcaption>V1.2 实机 · 夜紫</figcaption><div class="stage"><img src="token-dark.png"></div></figure>
</div>
<div class="grid">
  {token_light_left}
  <figure><figcaption>V1.2 实机 · 浅薰衣草</figcaption><div class="stage"><img src="token-light.png"></div></figure>
</div>
<div class="grid">
  <figure><figcaption>V1.2 纯折线模式 · 夜紫</figcaption><div class="stage"><img src="token-line-dark.png"></div></figure>
  <figure><figcaption>V1.2 空状态 · 夜紫</figcaption><div class="stage"><img src="token-empty-dark.png"></div></figure>
</div>
<div class="grid">
  <figure><figcaption>V1.2 闲聊 · 首次未配置自动展开</figcaption><div class="stage"><img src="chat-dark-expanded.png"></div></figure>
  <figure><figcaption>V1.2 实机 · 超时重试态</figcaption><div class="stage"><img src="chat-dark-retry.png"></div></figure>
</div>

<h2>2. 猫娘闲聊 · Gemini（连接折叠、气泡对话与重试）</h2>
<div class="grid">
  {chat_dark_left}
  <figure><figcaption>V1.2 实机 · 夜紫（已配置折叠）</figcaption><div class="stage"><img src="chat-dark-collapsed.png"></div></figure>
</div>
<div class="grid">
  {chat_light_left}
  <figure><figcaption>V1.2 实机 · 浅薰衣草（已配置折叠）</figcaption><div class="stage"><img src="chat-light-collapsed.png"></div></figure>
</div>
</html>
"""
    (output_dir / "v12-compare.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == "windows", f"expected windows platform, got {app.platformName()}"
    pack_arg, out_arg = map(Path, sys.argv[1:3])
    render_all(pack_arg, out_arg)
    print(f"PASS: rendered V1.2 review screenshots and HTML to {out_arg}")

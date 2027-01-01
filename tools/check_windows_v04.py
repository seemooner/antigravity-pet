"""Validate the star card, settings, and native tray with an isolated Windows profile."""
import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import diagnostics
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from quota_contract import Bucket
from quota_history import QuotaSnapshot, append_snapshot
from transitions import PoseEntries


def run(window, profile, resumed):
    controls = window.controls
    assert controls.tray and controls.tray.isVisible()
    assert controls.tray.toolTip() == window.windowTitle() == diagnostics.TITLE
    assert controls.tray.contextMenu() is controls.menu
    assert window._quota_ui is None and controls._settings is None
    controls.reveal()
    QTest.keyClick(window, Qt.Key_Q)
    panel = window.quota_ui
    assert panel.detail.isVisible() and panel.history_view.plot.view.points
    assert panel.dial.value is not None
    if resumed:
        options = controls.preferences.options
        assert options.theme == "light" == panel.dial.theme
        assert not options.always_on_top and not (window.windowFlags() & Qt.WindowStaysOnTopHint)
        assert not options.random_peek and options.start_hidden
        assert options.refresh_minutes == 0 and not window.quota_client.periodic.isActive()
        assert panel.group == "Claude / GPT"
        print("Restart preserved card theme, group, topmost state, random peek, refresh and start-hidden")
        return
    assert panel.dial.theme == "dark"
    assert panel.detail.grab().save(str(profile / "star-card-dark.png"))
    panel.groups.setCurrentText("Claude / GPT")
    panel.detail.hide()
    controls.refresh_menu()
    actions = {action.text(): action for action in controls.menu.actions()}
    for group, names in (("额度与统计", ("查看额度", "查阅星盘")), ("互动与陪伴", ("手动动作",)),
                         ("贴边与位置", ("找回桌宠",))):
        assert set(names) <= {a.text() for a in actions[group].menu().actions()}
    for text in ("桌宠设置", "隐藏桌宠", "退出桌宠"):
        assert text in actions
    actions["隐藏桌宠"].trigger()
    assert not window.isVisible() and controls.tray.isVisible()
    controls.refresh_menu()
    actions = {action.text(): action for action in controls.menu.actions()}
    next(a for a in actions["贴边与位置"].menu().actions() if a.text() == "找回桌宠").trigger()
    assert window.isVisible() and window.timer.isActive()
    actions["桌宠设置"].trigger()
    dialog = controls.settings
    assert dialog.isVisible()
    assert dialog.grab().save(str(profile / "settings.png"))
    dialog.theme.setCurrentIndex(dialog.theme.findData("light"))
    dialog.top.setChecked(False)
    dialog.peek.setChecked(False)
    dialog.refresh.setCurrentIndex(dialog.refresh.findData(0))
    dialog.hidden.setChecked(True)
    save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
    QTest.mouseClick(save, Qt.LeftButton)
    assert not dialog.isVisible()
    controls.view_quota()
    assert panel.dial.theme == "light"
    assert not window.quota_client.periodic.isActive()
    assert panel.detail.grab().save(str(profile / "star-card-light.png"))
    print("Native tray menus and settings passed; dark/light card renders exported")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    assert app.platformName() == "windows"
    app.setQuitOnLastWindowClosed(False)
    args.profile.mkdir(parents=True, exist_ok=True)
    history = args.profile / "quota-history.json"
    if not args.resume:
        assert not history.exists()
        for day, value in ((3, .68), (2, .54), (1, .41)):
            stamp = datetime.now(UTC) - timedelta(days=day)
            groups = {
                "Gemini": (Bucket("5h", value, stamp + timedelta(hours=3)),
                           Bucket("weekly", .83, stamp + timedelta(days=5))),
                "Claude / GPT": (Bucket("5h", .45, stamp + timedelta(hours=2)),
                                Bucket("weekly", .62, stamp + timedelta(days=4))),
            }
            append_snapshot(history, QuotaSnapshot(stamp, groups))
    prefs = Preferences(args.profile / "settings.ini")
    poses = PoseEntries(args.pack / "index.json", args.pack / "pose-transitions.json")
    widget = Pet(MotionPack(args.pack), entries=poses, live_quota=True, history_path=history,
                 preferences=prefs)
    widget.move(app.primaryScreen().availableGeometry().center() - QPoint(128, 128))
    # Confirm the native controls without spending an AG request on these fixtures.
    widget.quota_client.close()
    try:
        with patch.object(widget.quota_client, "_launch"):
            run(widget, args.profile, args.resume)
    finally:
        widget.close()

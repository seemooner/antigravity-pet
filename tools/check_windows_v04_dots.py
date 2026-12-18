"""Exercise migration confirmation and quota-source states in native Qt widgets."""
import argparse
from datetime import UTC, datetime
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from quota_contract import Bucket
from quota_history import QuotaSnapshot, append_snapshot


def validate(widget, prefs):
    widget.show()
    client = widget.quota_client
    panel = widget.quota_ui
    settings = widget.controls.settings
    initial = prefs.options
    settings.open_current()
    data = {"theme": "light", "refresh_minutes": "0", "quota_group": "Claude/GPT",
            "start_hidden": True, "random_peek": "invalid"}
    dialog = settings.open_import_preview(data)
    dialog.show()
    buttons = dialog.findChild(QDialogButtonBox)
    QTest.mouseClick(buttons.button(QDialogButtonBox.Cancel), Qt.LeftButton)
    assert prefs.options == initial and not prefs.path.exists()

    dialog = settings.open_import_preview(data)
    dialog.show()
    buttons = dialog.findChild(QDialogButtonBox)
    QTest.mouseClick(buttons.button(QDialogButtonBox.Apply), Qt.LeftButton)
    assert prefs.options.theme == "light" and prefs.options.refresh_minutes == 0
    assert prefs.options.quota_group == "Claude/GPT"
    assert prefs.options.start_hidden == initial.start_hidden
    assert prefs.options.random_peek == initial.random_peek
    assert Preferences(prefs.path).options == prefs.options
    assert panel.dial.theme == "light"
    settings.hide()
    print("Windows migration: cancel left settings absent; Apply saved only valid allowlisted fields")

    panel.open()
    assert panel.detail.isVisible() and "已恢复上次读数" in panel.status.text()
    initial_reading = panel.reading.text()
    captured = client.state.updated_at
    before = client.history_path.read_bytes()
    # Start through refresh so the timeout carries the actual retry policy.
    assert client.refresh()
    client.stage = "usage"
    client.changed.emit()
    assert "正在刷新额度" in panel.status.text() and panel.reading.text() == initial_reading
    client._finish("timeout")
    assert panel.reading.text() == initial_reading and "刷新超时" in panel.status.text()
    assert not client.retry.isActive() and "缓存" in panel.status.text()
    assert "将自动重试" not in panel.status.text()
    client.periodic.start(300000)
    assert client.refresh()
    client.stage = "usage"
    client._finish("offline")
    assert client.retry.isActive() and "将自动重试" in panel.status.text()
    assert "缓存" in panel.status.text()
    assert client.state.updated_at == captured and client.history_path.read_bytes() == before

    assert client.refresh() and not client.retry.isActive()
    client.state.groups = {"Gemini Models": (Bucket("5h", .61, captured),)}
    client.state.status = "fresh"
    client.changed.emit()
    assert panel.group == "Claude/GPT" and "仅有历史记录" in panel.status.text()
    assert panel.dial.value is None and panel.history_view.plot.view.points
    assert "上次成功" not in panel.status.text()
    panel.groups.setCurrentText("Gemini Models")
    assert panel.dial.value == .61
    client.history_error = "历史读取失败"
    client.changed.emit()
    assert "历史读取失败" in panel.history_view.summary.text() and panel.dial.value == .61
    print("Windows card: restored, refreshing, timeout, fresh, history-only and independent history error")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    assert app.platformName() == "windows"
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory() as folder:
        prefs = Preferences(Path(folder) / "settings.ini")
        path = Path(folder) / "quota-history.json"
        stamp = datetime.now(UTC)
        append_snapshot(path, QuotaSnapshot(stamp, {"Gemini Models": (Bucket("5h", .65, stamp),),
                                                   "Claude/GPT": (Bucket("5h", .44, stamp),)}))
        window = Pet(MotionPack(args.pack), live_quota=True, history_path=path, preferences=prefs)
        try:
            with patch.object(window.quota_client, "_launch"):
                validate(window, prefs)
        finally:
            window.close()

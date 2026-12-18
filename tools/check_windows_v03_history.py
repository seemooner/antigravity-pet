"""Check quota history across Windows process starts and through the actual controls."""
import argparse
from datetime import UTC, datetime, timedelta
from os import getpid
from pathlib import Path
import sys
from time import monotonic, sleep
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_v01 import Pet
from quota_contract import Bucket
from quota_history import QuotaSnapshot, append_snapshot, read_history
from transitions import PoseEntries


def wait_for(predicate):
    until = monotonic() + 30
    while monotonic() < until:
        QApplication.processEvents()
        if predicate():
            return
        sleep(.01)
    raise AssertionError("Windows state did not arrive")


def open_panel(pet):
    pet.show()
    QTest.keyClick(pet, Qt.Key_Q)
    assert pet.quota_ui.detail.isVisible()
    return pet.quota_ui


def write_live(pet, path):
    assert not path.exists()
    panel = open_panel(pet)
    client = pet.quota_client
    wait_for(lambda: not client.busy and client.state.status == "fresh")
    snapshots = read_history(path)
    assert len(snapshots) == 1 == len(client.history)
    assert snapshots[0].captured_at == client.state.updated_at
    assert panel.history_view.plot.view.points and len(client.state.groups) >= 1
    print(f"pid={getpid()} real AG {client.version}, one snapshot saved", flush=True)


def restart_timeout(pet, path):
    old = read_history(path)
    original = path.read_bytes()
    assert len(old) == 1
    client = pet.quota_client
    panel = open_panel(pet)
    state = client.state
    assert state.status == "cached" and "已恢复上次读数" in panel.status.text()
    assert state.updated_at == old[0].captured_at and state.groups == old[0].groups
    assert len(client.history) == 1 and len(panel.history_view.plot.view.points) == 1
    reading = panel.reading.text()
    def slow_usage():
        client.deadline.setInterval(250)
        client._launch("usage", sys.executable, ["-c", "import time; time.sleep(8)"])

    with patch.object(client, "_usage", side_effect=slow_usage):
        QTest.mouseClick(panel.refresh, Qt.LeftButton)
        assert client.busy
        wait_for(lambda: not client.busy and state.status == "timeout")
    assert "刷新超时" in panel.status.text()
    assert state.updated_at == old[0].captured_at and panel.reading.text() == reading
    assert len(client.history) == len(read_history(path)) == 1
    assert path.read_bytes() == original
    print(f"pid={getpid()} recovered 1 snapshot; timeout kept reading, timestamp "
          "and history bytes unchanged (1 -> 1)", flush=True)


def test_ranges(pet, path):
    with patch.object(pet.quota_client, "_launch"):
        panel = open_panel(pet)
        history = panel.history_view
        for step, label, points in ((Qt.Key_Home, "7 天", 1), (Qt.Key_Down, "30 天", 2),
                                    (Qt.Key_Down, "全部历史", 3)):
            QTest.keyClick(history.period, step)
            QApplication.processEvents()
            assert history.period.currentText() == label
            assert len(history.plot.view.points) == points
            assert f"{points} 个实测点" in history.summary.text()
            assert len(history.plot.view.segments) == points
            assert not history.plot.grab().isNull()
            print(f"{label}: {points} points, {points} separated segments", flush=True)
        assert panel.detail.grab().save(str(path.with_suffix(".png")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("mode", choices=("write-live", "restart-timeout", "fixture-ranges"))
    parser.add_argument("history", type=Path)
    args = parser.parse_args()
    application = QApplication(sys.argv[:1])
    if application.platformName() != "windows":
        raise SystemExit("Use the native Windows Qt backend")
    if args.mode == "fixture-ranges":
        assert not args.history.exists()
        now = datetime.now(UTC)
        for age, remaining in ((46, .5), (14, .75), (2, .25)):
            sampled = now - timedelta(days=age)
            append_snapshot(args.history, QuotaSnapshot(
                sampled, {"Gemini": (Bucket("5h", remaining, sampled + timedelta(hours=5)),)}))
    poses = PoseEntries(args.pack / "index.json", args.pack / "pose-transitions.json")
    widget = Pet(MotionPack(args.pack), entries=poses, live_quota=True, history_path=args.history)
    widget.move(application.primaryScreen().availableGeometry().center() - QPoint(128, 128))
    try:
        if args.mode == "write-live":
            write_live(widget, args.history)
        elif args.mode == "restart-timeout":
            restart_timeout(widget, args.history)
        else:
            test_ranges(widget, args.history)
    finally:
        widget.close()

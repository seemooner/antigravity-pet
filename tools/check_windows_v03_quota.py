"""Verify real quota, injected subprocess timeout, and recovery in a Windows window."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import MotionPack
from pet_v01 import Pet
from transitions import PoseEntries


def verify(app, pet):
    def wait_for(predicate):
        deadline = monotonic() + 45
        while monotonic() < deadline:
            app.processEvents()
            if predicate():
                return
            sleep(.01)
        raise AssertionError(f"Timed out while waiting for quota, state={pet.quota_client.state.status}")

    client = pet.quota_client
    panel = pet.quota_ui
    state = client.state
    QTest.keyClick(pet, Qt.Key_Q)
    assert panel.detail.isVisible()
    wait_for(lambda: state.status == "fresh" and not client.busy)
    if not state.groups:
        raise AssertionError("No quota groups")
    for i in range(panel.groups.count()):
        panel.groups.setCurrentIndex(i)
        for bucket in state.groups[panel.group]:
            assert panel.local_time(bucket.resets_at) in panel.reading.text()
            assert f"{bucket.remaining_fraction:.0%}" in panel.reading.text()
    groups, updated_at, text = state.groups, state.updated_at, panel.reading.text()
    print(f"AG {client.version}: {len(groups)} live groups, all quota windows and resets shown", flush=True)

    interval = client.deadline.interval()
    client.deadline.setInterval(250)
    try:
        with patch.object(client, "_usage", side_effect=lambda: client._launch(
                "usage", sys.executable, ["-c", "import time; time.sleep(8)"])):
            QTest.mouseClick(panel.refresh, Qt.LeftButton)
            assert client.busy and not client.refresh()
            wait_for(lambda: state.status == "timeout" and not client.busy)
            assert state.groups is groups and state.updated_at == updated_at
            assert panel.reading.text() == text and "刷新超时" in panel.status.text()
            assert panel.local_time(updated_at) in panel.status.text()
    finally:
        client.deadline.setInterval(interval)
    print("Timeout: same readings, reset times and last-success timestamp; duplicate refresh suppressed", flush=True)

    QTest.mouseClick(panel.refresh, Qt.LeftButton)
    wait_for(lambda: state.status == "fresh" and not client.busy)
    assert state.updated_at > updated_at and "刷新超时" not in panel.status.text()
    print("Real AG refresh recovered and advanced the last-success timestamp", flush=True)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("pack", type=Path)
    args.add_argument("--trace", type=Path)
    inputs = args.parse_args()
    application = QApplication(sys.argv[:1])
    if application.platformName() != "windows":
        raise SystemExit("Use the native Windows Qt backend")
    poses = PoseEntries(inputs.pack / "index.json", inputs.pack / "pose-transitions.json")
    with TemporaryDirectory() as temp:
        widget = Pet(MotionPack(inputs.pack), inputs.trace, poses, live_quota=True,
                     history_path=Path(temp) / "quota-history.json")
        widget.move(application.primaryScreen().availableGeometry().center() - QPoint(128, 128))
        widget.show()
        try:
            verify(application, widget)
        finally:
            widget.close()

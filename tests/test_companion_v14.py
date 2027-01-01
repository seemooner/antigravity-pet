"""V1.4 offline companion domain, persistence, dialog, and integration tests."""
from dataclasses import replace
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lz4 import block
from PySide6.QtCore import Qt
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu

from chat_dialog import ChatDialog
from companion_dialog import CompanionDialog, ResetConfirmDialog
from companion_state import (
    DAILY_POINT_CAP,
    INTERACTION_KINDS,
    INTERACTION_POINTS,
    MILESTONES,
    PRESENCE_POINTS,
    STAGES,
    CompanionSnapshot,
    CompanionStore,
    empty_snapshot,
    evaluate_milestones,
    resolve_stage,
    stage_progress,
    tune_tap_feedback,
)
from motion import MotionPack
from pet_preferences import Preferences
from pet_v01 import Pet
from star_card_style import card_style


def _make_pack(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    chunk = block.compress(bytes((120, 80, 220, 255)), store_size=False)
    (folder / "frames.bin").write_bytes(chunk)
    frame = [[0, len(chunk), 0, 0, 1, 1, 33]]
    tracks = {
        name: {"scale": 1.0, "offset": [0, 0], "frames": list(frame)}
        for name in ("idle", "lift", "hold", "land", "quota", "blink", "happy", "pat", "tail_glance", "shy")
    }
    for side in ("left", "right"):
        tracks[f"edge_enter_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 21}
        tracks[f"edge_peek_{side}"] = {"scale": 1.0, "offset": [0, 0], "frames": frame * 78}
    (folder / "index.json").write_text(
        json.dumps({"schema": 1, "size": 256, "tracks": tracks}),
        encoding="utf-8",
    )


class _FakeReply:
    def __init__(self, payload: bytes, status: int = 200):
        self._payload = payload
        self._status = status
        self.deleted = False

    def attribute(self, attr):
        if attr == QNetworkRequest.HttpStatusCodeAttribute:
            return self._status
        return None

    def error(self):
        return QNetworkReply.NoError

    def bytesAvailable(self):
        return len(self._payload)

    def readAll(self):
        return self._payload

    def deleteLater(self):
        self.deleted = True


class CompanionStateTests(unittest.TestCase):
    def test_empty_snapshot_and_stage_dual_gating(self):
        snap = empty_snapshot()
        self.assertIsNone(snap.first_met_date)
        self.assertEqual(snap.active_days_count, 0)
        self.assertEqual(snap.total_interactions, 0)
        self.assertEqual(set(snap.interactions.keys()), set(INTERACTION_KINDS))
        self.assertEqual(resolve_stage(snap).level, 1)

        # Days satisfied without enough points stays at stage 1.
        days_only = CompanionSnapshot(
            first_met_date="2026-12-01",
            active_days=tuple(f"2026-12-0{d}" for d in range(1, 5)),
            total_points=20,
            daily_points_date="2026-12-04",
            daily_points_earned=6,
            interactions={k: 0 for k in INTERACTION_KINDS},
            milestones={"first_met": "2026-12-01"},
        )
        self.assertEqual(resolve_stage(days_only).level, 1)
        prog = stage_progress(days_only)
        self.assertEqual(prog.next_stage.level, 2)
        self.assertIn("10 点陪伴值", prog.hint)
        self.assertNotIn("天", prog.hint)

        # Points satisfied without enough days stays at stage 1.
        pts_only = CompanionSnapshot(
            first_met_date="2026-12-01",
            active_days=("2026-12-01", "2026-12-02"),
            total_points=40,
            daily_points_date="2026-12-02",
            daily_points_earned=20,
            interactions={k: 0 for k in INTERACTION_KINDS},
            milestones={"first_met": "2026-12-01"},
        )
        self.assertEqual(resolve_stage(pts_only).level, 1)
        self.assertIn("1 天", stage_progress(pts_only).hint)

        # Verify all 5 stages resolve and max stage reports 1.0 progress.
        for stage in STAGES:
            days = tuple(f"2026-01-{i:02d}" for i in range(1, min(stage.min_days, 31) + 1))
            if stage.min_days > 31:
                days = days + tuple(f"2026-02-{i:02d}" for i in range(1, stage.min_days - 30))
            s = CompanionSnapshot(
                first_met_date=days[0] if days else None,
                active_days=days,
                total_points=stage.min_points,
                daily_points_date=None,
                daily_points_earned=0,
                interactions={k: 0 for k in INTERACTION_KINDS},
                milestones={},
            )
            self.assertEqual(resolve_stage(s).level, stage.level)
        max_snap = CompanionSnapshot(
            first_met_date="2026-01-01",
            active_days=tuple(f"2026-01-{i:02d}" for i in range(1, 32))
            + tuple(f"2026-02-{i:02d}" for i in range(1, 16)),
            total_points=500,
            daily_points_date="2026-02-15",
            daily_points_earned=6,
            interactions={k: 0 for k in INTERACTION_KINDS},
            milestones={},
        )
        max_prog = stage_progress(max_snap)
        self.assertIsNone(max_prog.next_stage)
        self.assertEqual(max_prog.ratio, 1.0)
        self.assertIn("最高陪伴阶段", max_prog.hint)

    def test_presence_dedup_and_daily_cap(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "companion-state-v1.json"
            store = CompanionStore(path, today_provider=lambda: "2026-12-19")
            self.assertTrue(store.record_presence())
            self.assertEqual(store.snapshot.total_points, PRESENCE_POINTS)
            self.assertEqual(store.snapshot.active_days, ("2026-12-19",))
            mtime_before = path.stat().st_mtime_ns

            # Same-day repeat presence is a no-op with 0 extra points/writes.
            self.assertFalse(store.record_presence("2026-12-19"))
            self.assertEqual(store.snapshot.total_points, PRESENCE_POINTS)
            self.assertEqual(path.stat().st_mtime_ns, mtime_before)

            # 7 interactions fill daily cap (6 + 7*2 = 20); 8th+ still increments count.
            for _ in range(9):
                store.record_interaction("tap", today_iso="2026-12-19")
            self.assertEqual(store.snapshot.total_points, DAILY_POINT_CAP)
            self.assertEqual(store.snapshot.daily_points_earned, DAILY_POINT_CAP)
            self.assertEqual(store.snapshot.interactions["tap"], 9)

            # Next day resets daily cap and awards presence again.
            self.assertTrue(store.record_presence("2026-12-20"))
            self.assertEqual(store.snapshot.active_days_count, 2)
            self.assertEqual(store.snapshot.daily_points_earned, PRESENCE_POINTS)
            self.assertEqual(store.snapshot.total_points, DAILY_POINT_CAP + PRESENCE_POINTS)
            store.record_interaction("chat", today_iso="2026-12-20")
            self.assertEqual(store.snapshot.total_points, DAILY_POINT_CAP + PRESENCE_POINTS + INTERACTION_POINTS)

    def test_milestones_unlock_and_preserve_dates(self):
        days = tuple(f"2026-11-{i:02d}" for i in range(1, 31))
        snap = CompanionSnapshot(
            first_met_date=days[0],
            active_days=days,
            total_points=400,
            daily_points_date=days[-1],
            daily_points_earned=6,
            interactions={"tap": 20, "manual": 0, "quota": 10, "peek": 0, "chat": 5},
            milestones={"first_met": "2026-11-01"},
        )
        achieved = evaluate_milestones(snap, "2026-12-19")
        self.assertEqual(set(achieved.keys()), {spec.id for spec in MILESTONES})
        self.assertEqual(achieved["first_met"], "2026-11-01")
        self.assertEqual(achieved["week_together"], "2026-12-19")
        self.assertEqual(achieved["month_together"], "2026-12-19")

    def test_tune_tap_feedback(self):
        tracks = {"pat", "happy", "tail_glance", "shy"}
        self.assertEqual(tune_tap_feedback(1, "tail_glance", tracks, tap_count=4), "tail_glance")
        self.assertEqual(tune_tap_feedback(2, "tail_glance", tracks, tap_count=4), "tail_glance")
        self.assertEqual(tune_tap_feedback(3, "tail_glance", tracks, tap_count=3), "tail_glance")
        self.assertEqual(tune_tap_feedback(3, "tail_glance", tracks, tap_count=4), "happy")
        self.assertEqual(tune_tap_feedback(4, "tail_glance", tracks, tap_count=2), "happy")
        self.assertEqual(tune_tap_feedback(5, "tail_glance", tracks, tap_count=1), "tail_glance")
        self.assertEqual(tune_tap_feedback(4, "pat", tracks, tap_count=2), "pat")
        self.assertEqual(tune_tap_feedback(4, "tail_glance", {"tail_glance"}, tap_count=2), "tail_glance")

    def test_atomic_persistence_corrupt_recovery_and_reset(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "companion-state-v1.json"
            store = CompanionStore(path, today_provider=lambda: "2026-12-19")
            store.record_interaction("quota")
            store.record_interaction("manual")
            reloaded = CompanionStore(path, today_provider=lambda: "2026-12-19")
            self.assertFalse(reloaded.recovered_from_corrupt)
            self.assertEqual(reloaded.snapshot.interactions["quota"], 1)
            self.assertEqual(reloaded.snapshot.interactions["manual"], 1)
            self.assertIn("first_met", reloaded.snapshot.milestones)

            # Corrupt file falls back cleanly without crashing or deleting file before save.
            path.write_text("{broken json", encoding="utf-8")
            corrupt = CompanionStore(path, today_provider=lambda: "2026-12-19")
            self.assertTrue(corrupt.recovered_from_corrupt)
            self.assertEqual(corrupt.snapshot.active_days_count, 0)
            self.assertTrue(path.exists())

            # Wrong version also triggers safe fallback.
            path.write_text(json.dumps({"version": 99}), encoding="utf-8")
            bad_ver = CompanionStore(path)
            self.assertTrue(bad_ver.recovered_from_corrupt)

            # Reset clears state and writes valid empty JSON.
            corrupt.reset()
            self.assertFalse(corrupt.recovered_from_corrupt)
            self.assertEqual(corrupt.snapshot, empty_snapshot())
            clean_reload = CompanionStore(path)
            self.assertFalse(clean_reload.recovered_from_corrupt)
            self.assertEqual(clean_reload.snapshot.total_interactions, 0)


class CompanionDialogAndIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bare_pet_runs_in_memory(self):
        with TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "pack"
            _make_pack(pack_dir)
            pet = Pet(MotionPack(pack_dir))
            try:
                self.assertIsNone(pet.companion.path)
                self.assertEqual(pet.companion.snapshot.active_days_count, 1)
            finally:
                pet.close()

    def test_menu_hooks_shortcut_theme_reset_and_accessibility(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_dir = root / "pack"
            _make_pack(pack_dir)
            prefs = Preferences(root / "settings.ini")
            pet = Pet(MotionPack(pack_dir), preferences=prefs)
            if pet.controls:
                pet.controls.fullscreen_timer.stop()
            try:
                expected_path = root / "companion-state-v1.json"
                self.assertEqual(pet.companion.path, expected_path)
                self.assertTrue(expected_path.is_file())

                pet.show()
                right_menu = QMenu()
                tray_menu = QMenu()
                pet.populate_menu(right_menu, from_tray=False)
                pet.populate_menu(tray_menu, from_tray=True)
                seq = lambda m: ["---" if a.isSeparator() else a.text() for a in m.actions()]
                self.assertEqual(seq(right_menu), seq(tray_menu))
                items = seq(right_menu)
                interaction = next(a for a in right_menu.actions() if a.text() == "互动与陪伴").menu()
                self.assertEqual(items.count("---"), 2)
                self.assertIn("陪伴纪念", seq(interaction))

                # Qt.Key_M opens CompanionDialog.
                QTest.keyClick(pet, Qt.Key_M)
                dialog = pet.controls.companion
                self.assertIsInstance(dialog, CompanionDialog)
                self.assertTrue(dialog.isVisible())

                # Interaction hooks update counts and live-refresh the dialog.
                pet.start_interaction("happy")
                self.assertEqual(pet.companion.snapshot.interactions["manual"], 1)
                self.assertIn("手动 1", dialog.breakdown_label.text())

                # Force idle via ActionMachine API before star dial.
                pet.manual = None
                pet.machine.finish_playback(pet.machine.update().animation_id)
                pet.start_quota()
                self.assertEqual(pet.companion.snapshot.interactions["quota"], 1)

                # Tap feedback hook via real press/release state transition.
                pet.manual = None
                pet.machine.finish_playback(pet.machine.update().animation_id)
                gesture = pet.machine.press((10, 10))
                self.assertTrue(pet.machine.release(gesture))
                pet.play_tap_feedback(gesture, True)
                self.assertEqual(pet.companion.snapshot.interactions["tap"], 1)

                # Manual peek hook while docked.
                pet.clear_dock()
                pet.manual = None
                pet.machine.finish_playback(pet.machine.update().animation_id)
                pet.start_dock("right")
                if pet.dock:
                    with patch.object(pet.dock, "request_peek", return_value=True), \
                         patch.object(pet.edge_policy, "request_peek") as mock_req:
                        from edge_dock import DockPhase, DockRequest, PlaybackIntent
                        mock_req.return_value = DockRequest(1, DockPhase.PEEK, "right", "edge_peek_right", PlaybackIntent.PEEK_OUT)
                        pet.request_peek()
                    self.assertEqual(pet.companion.snapshot.interactions["peek"], 1)
                    pet.clear_dock()

                # Chat reply hook.
                chat = ChatDialog(pet)
                fake_reply = _FakeReply(json.dumps({"choices": [{"message": {"content": "你好"}}]}).encode("utf-8"))
                chat.reply = fake_reply
                manual_before = pet.companion.snapshot.interactions["manual"]
                chat.finish(fake_reply, "嗨")
                self.assertEqual(pet.companion.snapshot.interactions["manual"], manual_before)
                self.assertEqual(pet.last_reaction[0], "chat")
                self.assertEqual(pet.companion.snapshot.interactions["chat"], 1)
                self.assertIn("闲聊 1", dialog.breakdown_label.text())
                self.assertEqual(pet.last_chat_cue, "hello")
                chat.reply = fake_reply
                chat.finish(fake_reply, "今天不开心，能抱抱我吗？")
                self.assertEqual(pet.mood.read(), "fond")
                self.assertEqual(pet.last_chat_cue, "comfort")
                self.assertEqual(pet.companion.snapshot.interactions["chat"], 2)
                self.assertEqual(pet.companion.snapshot.interactions["manual"], manual_before)
                chat.close()

                # Theme sync dark -> light.
                prefs.options = replace(prefs.options, theme="light")
                pet.controls.apply_options()
                self.assertEqual(dialog.theme, "light")
                self.assertIn("#fcfaff", dialog.styleSheet())

                # Accessibility & TabFocus checks.
                for w in (dialog.reset_button, dialog.close_button):
                    self.assertTrue(bool(w.focusPolicy() & Qt.TabFocus))
                    self.assertTrue(bool(w.accessibleName()))
                self.assertTrue(bool(dialog.progress_bar.accessibleName()))

                # Single-font QSS audit on CompanionDialog and ResetConfirmDialog.
                confirm = ResetConfirmDialog(dialog, "dark")
                try:
                    for w in (confirm.cancel_btn, confirm.confirm_btn):
                        self.assertTrue(bool(w.focusPolicy() & Qt.TabFocus))
                    for sheet in (dialog.styleSheet(), confirm.styleSheet(), card_style("dark"), card_style("light")):
                        self.assertNotIn("sans-serif", sheet.casefold())
                        for match in re.findall(r"font-family\s*:\s*([^;]+);", sheet):
                            self.assertNotIn(",", match, f"multi-font list found: {match}")
                    # Cancel preserves state.
                    confirm.reject()
                    self.assertGreater(pet.companion.snapshot.total_interactions, 0)
                finally:
                    confirm.deleteLater()

                # Confirmed reset clears state and displays notice.
                with patch.object(ResetConfirmDialog, "exec", return_value=QDialog.Accepted):
                    dialog.confirm_reset()
                self.assertEqual(pet.companion.snapshot.active_days_count, 0)
                self.assertEqual(pet.companion.snapshot.total_interactions, 0)
                self.assertIn("已重置", dialog.notice_label.text())
                self.assertFalse(dialog.notice_label.isHidden())
            finally:
                pet.close()


if __name__ == "__main__":
    unittest.main()

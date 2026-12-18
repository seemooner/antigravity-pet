from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from legacy_history_import import import_bailong_history, load_bailong_ag_snapshots, preview_bailong_history
from quota_history import read_history
from quota_timeline import query_timeline


def _create_bailong_db(path: Path, rows: list[tuple]) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("""
            CREATE TABLE provider_quota_samples (
                provider TEXT NOT NULL,
                group_name TEXT NOT NULL,
                window_name TEXT NOT NULL,
                observed REAL NOT NULL,
                remaining REAL NOT NULL,
                resets REAL,
                PRIMARY KEY(provider, group_name, window_name, observed)
            )
        """)
        conn.executemany(
            "INSERT INTO provider_quota_samples (provider, group_name, window_name, observed, remaining, resets) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()


class LegacyHistoryImportTests(unittest.TestCase):
    def test_filters_maps_downsamples_and_imports_idempotently(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "quota-snapshots.sqlite3"
            target_path = root / "quota-history-v2.json"

            t0 = 1797390000.0
            reset = t0 + 3600.0
            rows = [
                # Non-AG provider should be ignored completely.
                ("codex", "Codex", "5小时", t0, 50.0, reset),
                # t0: full 5h without reset + partial weekly.
                ("ag", "Claude and GPT models", "5小时", t0, 100.0, None),
                ("ag", "Claude and GPT models", "一周", t0, 75.5, reset),
                # t0 + 60s: same fraction -> dropped by 300s downsampling.
                ("ag", "Claude and GPT models", "5小时", t0 + 60.0, 100.0, None),
                ("ag", "Claude and GPT models", "一周", t0 + 60.0, 75.5, reset),
                # t0 + 120s: fraction changed -> kept despite <300s gap.
                ("ag", "Claude and GPT models", "5小时", t0 + 120.0, 90.0, reset),
                ("ag", "Claude and GPT models", "一周", t0 + 120.0, 75.5, reset),
                # t0 + 480s: unchanged fraction, >=300s gap -> kept.
                ("ag", "Claude and GPT models", "5小时", t0 + 480.0, 90.0, reset),
                ("ag", "Claude and GPT models", "一周", t0 + 480.0, 75.5, reset),
                # Invalid row: <100% with NULL reset -> skipped.
                ("ag", "Gemini Models", "5小时", t0 + 500.0, 42.0, None),
                # Unknown window -> skipped.
                ("ag", "Gemini Models", "每月", t0 + 500.0, 80.0, reset),
                # Final endpoint -> always kept.
                ("ag", "Gemini Models", "5小时", t0 + 520.0, 85.0, reset),
            ]
            _create_bailong_db(db_path, rows)
            before_mtime = db_path.stat().st_mtime_ns

            kept, total_rows, total_snaps, skipped = load_bailong_ag_snapshots(db_path, min_interval_seconds=300)
            self.assertEqual(total_rows, 11)  # only provider='ag'
            self.assertEqual(total_snaps, 5)  # t0, t0+60, t0+120, t0+480, t0+520
            self.assertEqual(skipped, 2)
            self.assertEqual(len(kept), 4)  # t0+60 dropped

            preview = preview_bailong_history(db_path, target_path)
            self.assertEqual(preview.new_snapshots, 4)
            self.assertEqual(preview.duplicate_snapshots, 0)
            self.assertEqual(preview.groups, ("Claude and GPT models", "Gemini Models"))
            self.assertFalse(target_path.exists())

            first = import_bailong_history(db_path, target_path)
            self.assertEqual(first.added_snapshots, 4)
            self.assertTrue(target_path.is_file())
            self.assertEqual(json.loads(target_path.read_text(encoding="utf-8"))["version"], 2)

            # Re-importing must be an idempotent no-op.
            before_target_bytes = target_path.read_bytes()
            second = import_bailong_history(db_path, target_path)
            self.assertEqual(second.added_snapshots, 0)
            self.assertEqual(second.preview.duplicate_snapshots, 4)
            self.assertEqual(target_path.read_bytes(), before_target_bytes)

            # Source SQLite remained strictly untouched.
            self.assertEqual(db_path.stat().st_mtime_ns, before_mtime)

            # Imported history integrates cleanly with query_timeline.
            loaded = read_history(target_path)
            tl = query_timeline(
                loaded,
                group="Claude and GPT models",
                window="5h",
                period="all",
                display_tz=timezone.utc,
                now=datetime.fromtimestamp(t0 + 600.0, tz=timezone.utc),
            )
            self.assertEqual([p.remaining_fraction for p in tl.points], [1.0, 0.9, 0.9])

    def test_corrupt_target_and_missing_db_are_rejected_safely(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "quota-snapshots.sqlite3"
            _create_bailong_db(db_path, [("ag", "Gemini Models", "5小时", 1797390000.0, 100.0, None)])
            corrupt = root / "corrupt.json"
            corrupt.write_text("{broken", encoding="utf-8")
            with self.assertRaises(ValueError):
                import_bailong_history(db_path, corrupt)
            self.assertEqual(corrupt.read_text(encoding="utf-8"), "{broken")

            with self.assertRaises(FileNotFoundError):
                preview_bailong_history(root / "missing.sqlite3", root / "out.json")

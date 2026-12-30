from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
from time import perf_counter
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget

import token_audit as source
from token_panel import TokenDialog
from test_token_daily import ID, MIDNIGHT, field, step


def fixture(path, trajectory="one", amount=17, seconds=MIDNIGHT):
    raw = field(1, field(4, field(2, amount))) + field(2, b"\x01") + field(4, ID)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("CREATE TABLE trajectory_meta(trajectory_id TEXT);"
                         "CREATE TABLE gen_metadata(idx INTEGER,data BLOB);"
                         "CREATE TABLE steps(idx INTEGER,metadata BLOB);")
        db.execute("INSERT INTO trajectory_meta VALUES(?)", (trajectory,))
        db.execute("INSERT INTO gen_metadata VALUES(1,?)", (raw,))
        db.execute("INSERT INTO gen_metadata VALUES(2,NULL)")
        db.execute("INSERT INTO steps VALUES(1,?)", (step(seconds),))
        db.commit()


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(source.clear_cache)
        source.clear_cache()
        self.folder = Path(tmp.name).resolve()
        self.path = self.folder / "a.db"

    def scan(self, **kwargs):
        return source.audit(self.folder, now=MIDNIGHT, **kwargs)

    def test_moving_start_and_end_window(self):
        fixture(self.path, seconds=MIDNIGHT + 301)
        with patch.object(source, "_read_candidates", wraps=source._read_candidates) as read:
            for offset in (0, 1, 6, 0):
                now = MIDNIGHT + offset
                actual = source.audit(self.folder, now=now)
                self.assertEqual(actual, source.audit(self.folder, now=now, use_cache=False))
                self.assertEqual(bool(actual["daily"]), offset == 6)
                self.assertEqual(actual["unusable"], 1)
            self.assertEqual(read.call_count, 5)

    def test_cross_db_duplicates_and_conflicts(self):
        fixture(self.path)
        fixture(self.folder / "b.db", "two")
        fixture(self.folder / "c.db", "two")
        self.assertEqual(self.scan()["copied_events"], 1)
        fixture(self.folder / "d.db", "three", 22)
        fixture(self.folder / "e.db", "two", 23)
        result = self.scan()
        self.assertEqual(result["conflicting_ids"], 1)
        self.assertEqual(result["ambiguous_events"], 1)
        self.assertEqual(result, self.scan(use_cache=False))

    def test_wal_and_checkpoint(self):
        fixture(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("INSERT INTO gen_metadata VALUES(3,NULL)")
            db.commit()
            self.scan()
            with patch.object(source, "_read_candidates", wraps=source._read_candidates) as read:
                self.assertEqual(self.scan()["rows"], 3)
                read.assert_not_called()
                db.execute("INSERT INTO gen_metadata VALUES(4,NULL)")
                db.commit()
                self.assertEqual(self.scan()["rows"], 4)
                self.assertEqual(read.call_count, 1)
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
                self.assertEqual(self.scan()["rows"], 4)
                self.assertEqual(read.call_count, 2)

    def test_replacement_removal_corruption_and_repair(self):
        fixture(self.path)
        self.scan()
        other = self.folder / "replacement"
        fixture(other, amount=28)
        other.replace(self.path)
        self.assertEqual(self.scan()["input"], 28)
        self.path.rename(other)
        self.assertEqual(self.scan()["files"], 0)
        self.assertFalse(source._cache)
        self.path.write_bytes(b"invalid")
        for _ in range(2):
            self.assertEqual(self.scan()["failed"], 1)
            self.assertFalse(source._cache)
        other.replace(self.path)
        self.assertEqual(self.scan()["input"], 28)

    def test_cancel_and_unstable_read(self):
        fixture(self.path)
        fixture(self.folder / "b.db", "two")
        event = Event()
        read = source._read_candidates

        def cancel(path, cancelled):
            if path.name == "b.db":
                event.set()
            return read(path, cancelled)

        with patch.object(source, "_read_candidates", side_effect=cancel):
            self.assertIsNone(self.scan(cancelled=event))
        self.assertFalse(source._cache)
        event.clear()

        def change(path, cancelled):
            rows = read(path, cancelled)
            with closing(sqlite3.connect(path)) as db:
                db.execute("INSERT INTO gen_metadata VALUES(3,NULL)")
                db.commit()
            return rows

        with patch.object(source, "_read_candidates", side_effect=change):
            self.scan(cancelled=event)
        self.assertFalse(source._cache)
        self.assertEqual(self.scan()["rows"], 6)

    def test_legacy_read_one_signature_and_aggregate(self):
        fixture(self.path, amount=29, seconds=MIDNIGHT)
        rows = source.read_one(self.path, MIDNIGHT)
        self.assertEqual(len(rows), 2)
        agg = source.aggregate(rows)
        self.assertEqual(agg["input"], 29)
        self.assertEqual(agg["unusable"], 1)
        self.assertEqual(len(agg["daily"]), 1)

    def test_partial_failure_preserves_good_cache_and_evicts_bad(self):
        b = self.folder / "b.db"
        c = self.folder / "c.db"
        fixture(self.path, "one", 17)
        fixture(b, "two", 19)
        self.assertEqual(self.scan()["read"], 2)
        a_entry = source._cache[self.path]
        b.write_bytes(b"corrupt")
        fixture(c, "three", 23)
        res = self.scan()
        self.assertEqual((res["read"], res["failed"]), (2, 1))
        # Failed scan must not publish directory snapshot (c.db not added), keeps a.db, evicts broken b.db.
        self.assertIs(source._cache.get(self.path), a_entry)
        self.assertNotIn(b, source._cache)
        self.assertNotIn(c, source._cache)
        b.unlink()
        fixture(b, "two", 19)
        self.assertEqual(self.scan()["read"], 3)
        self.assertEqual(set(source._cache), {self.path, b, c})

    def test_unstable_cache_hit_rereads_and_fails_if_still_changing(self):
        fixture(self.path, amount=17)
        self.assertEqual(self.scan()["input"], 17)
        orig_sig = source._signature
        calls = 0

        def write_on_recheck(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                with closing(sqlite3.connect(path)) as db:
                    db.execute("INSERT INTO gen_metadata VALUES(3,NULL)")
                    db.commit()
            return orig_sig(path)

        with patch.object(source, "_signature", side_effect=write_on_recheck):
            res = self.scan()
        self.assertEqual((res["read"], res["failed"], res["rows"]), (1, 0, 3))

        # If signature keeps changing even after re-read, fail rather than return stale rows.
        tick = 0
        orig_read = source._read_candidates

        def keep_changing(path):
            nonlocal tick
            tick += 1
            if tick == 1:
                return source._cache[path][0]
            return (("changing", tick), None, None)

        with patch.object(source, "_signature", side_effect=keep_changing), \
             patch.object(source, "_read_candidates", wraps=orig_read) as reread:
            res = self.scan()
        self.assertEqual((res["read"], res["failed"]), (0, 1))
        self.assertEqual(reread.call_count, 1)
        self.assertNotIn(self.path, source._cache)

    def test_directory_isolation_and_budget(self):
        fixture(self.path)
        sub = self.folder / "sub"
        sub.mkdir()
        fixture(sub / "a.db", amount=31)
        with patch.object(source, "MAX_CACHE_ROWS", 3):
            self.assertEqual(self.scan()["input"], 17)
            self.assertEqual(source.audit(sub)["input"], 31)
            self.assertEqual(len(source._cache), 1)
            self.assertEqual(self.scan()["input"], 17)

    def test_reject_link_before_hit(self):
        fixture(self.path)
        self.scan()
        with patch.object(Path, "lstat", return_value=Mock(st_mode=0o120777)):
            self.assertEqual(self.scan()["failed"], 1)
        self.assertFalse(source._cache)

    def test_concurrent_scans(self):
        fixture(self.path)
        fixture(self.folder / "b.db", "two")
        expected = self.scan(use_cache=False)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.scan(), range(12)))
        self.assertEqual(results, [expected] * 12)

    def test_many_databases(self):
        for i in range(48):
            fixture(self.folder / f"{i}.db", str(i))
        for mode, expected in (("cold", 48), ("warm", 0)):
            with (patch.object(source, "_read_candidates", wraps=source._read_candidates) as read,
                  patch.object(sqlite3, "connect", wraps=sqlite3.connect) as opened):
                start = perf_counter()
                result = self.scan()
                elapsed = 1000 * (perf_counter() - start)
                print(f"48 DB {mode}: read={read.call_count} open={opened.call_count} {elapsed:.3f} ms")
                self.assertEqual(read.call_count, expected)
                self.assertEqual(opened.call_count, expected)
                self.assertEqual(result["read"], 48)
                self.assertEqual(result, self.scan(use_cache=False))


class SequenceTests(unittest.TestCase):
    @patch("token_panel.QThreadPool")
    def test_stale_and_shutdown(self, pool):
        app = QApplication.instance() or QApplication([])
        pet = QWidget()
        pet.preferences = None
        panel = TokenDialog(pet)
        self.addCleanup(panel.shutdown)
        ready = Mock()
        panel.result.ready.connect(ready)
        start = pool.globalInstance.return_value.start
        panel.scan()
        old = start.call_args.args[0]
        panel.poll.stop()
        panel.scan()
        current = start.call_args.args[0]
        with patch("token_panel.audit", side_effect=[None, {}, None]):
            old.run()
            panel.collect_scan()
            self.assertTrue(panel.poll.isActive())
            ready.assert_not_called()
            current.run()
            panel.collect_scan()
            ready.assert_called_once_with({})
            panel.scan()
            last = start.call_args.args[0]
            panel.shutdown()
            last.run()
            panel.mailbox.put((last.sequence, None))
            panel.collect_scan()
            app.processEvents()
            ready.assert_called_once_with({})

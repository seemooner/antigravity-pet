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
        self.assertTrue(old.cancelled.is_set())
        with patch("token_panel.audit", side_effect=[{}, None]):
            old.run()
            panel.mailbox.put((old.sequence, None))
            panel.collect_scan()
            self.assertTrue(panel.poll.isActive())
            ready.assert_not_called()
            current.run()
            panel.collect_scan()
            ready.assert_called_once_with({})
            panel.scan()
            last = start.call_args.args[0]
            panel.shutdown()
            self.assertTrue(last.cancelled.is_set())
            last.run()
            panel.mailbox.put((last.sequence, None))
            panel.collect_scan()
            app.processEvents()
            ready.assert_called_once_with({})


class SourcesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(source.clear_cache)
        source.clear_cache()
        root = Path(temp.name).resolve()
        self.primary = root / "standalone"
        self.orca = root / "orca"
        self.session = self.orca / "a" / "conversations"
        self.db = self.session / "one.db"

    def scan(self, **kwargs):
        return source.audit_sources(self.primary, self.orca, now=MIDNIGHT, **kwargs)

    def test_domain_and_removal(self):
        with self.assertRaises(FileNotFoundError):
            self.scan()
        self.session.mkdir(parents=True)
        self.assertEqual(self.scan()["files"], 0)
        fixture(self.db)
        self.assertEqual(self.scan()["input"], 17)
        self.primary.mkdir()
        fixture(self.primary / "other.db", "copy")
        result = self.scan()
        self.assertEqual((result["read"], result["copied_events"], result["input"]), (2, 1, 17))
        self.assertEqual(self.scan(use_cache=False), result)
        self.assertEqual(self.scan(), result)
        source.audit(self.primary)
        self.assertEqual(len(source._cache), 3)
        self.session.parent.rename(self.orca.parent / "removed")
        self.assertEqual(self.scan()["read"], 1)
        self.assertEqual(len(source._cache), 2)
        self.assertIn(self.primary / "other.db", source._cache)

    def test_permissions_links_and_sidecars(self):
        self.session.mkdir(parents=True)
        fixture(self.db)
        self.scan()
        with patch("token_audit.os.scandir", side_effect=PermissionError):
            self.assertEqual(self.scan()["failed"], 1)
        original = Path.lstat
        for target in (self.orca, self.session.parent, self.session, self.db,
                       self.db.with_name("one.db-wal"), self.db.with_name("one.db-shm")):
            def check(path):
                if path == target:
                    return Mock(st_mode=original(self.db).st_mode, st_file_attributes=1024)
                return original(path)
            with patch.object(Path, "lstat", check), patch("sqlite3.connect", side_effect=AssertionError):
                self.assertEqual(self.scan()["failed"], 1)
        for bad in ("relative", "//server/share/folder"):
            with self.assertRaises(ValueError):
                source.audit(bad)

    def test_hardlink_and_wal(self):
        import os
        self.primary.mkdir()
        self.session.mkdir(parents=True)
        fixture(self.db)
        alias = self.primary / "alias.db"
        os.link(self.db, alias)
        self.assertEqual(self.scan()["read"], 1)
        alias.unlink()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            self.scan()
            db.execute("INSERT INTO gen_metadata VALUES(3,NULL)")
            db.commit()
            self.assertEqual(self.scan()["rows"], 3)
            self.assertEqual(self.scan(use_cache=False), self.scan())

    def test_stale_commit_and_cancel(self):
        self.session.mkdir(parents=True)
        fixture(self.db)
        commit = source._commit
        for fail in (True, False):
            source.clear_cache()
            started, resume = Event(), Event()

            def delay(domain, gen, pending, failures, cancelled, **kwargs):
                if not started.is_set():
                    started.set()
                    resume.wait(5)
                    if fail:
                        failures.add(self.db)
                commit(domain, gen, pending, failures, cancelled, **kwargs)

            with patch.object(source, "_commit", delay), ThreadPoolExecutor(1) as pool:
                old = pool.submit(self.scan)
                self.assertTrue(started.wait(5))
                self.scan()
                key, entry = next(iter(source._cache.items()))
                resume.set()
                old.result()
                self.assertIs(source._cache[key], entry)
            cancel = Event()

            def late_cancel(*args, **kwargs):
                cancel.set()
                commit(*args, **kwargs)

            with patch.object(source, "_commit", late_cancel):
                self.scan(cancelled=cancel)
            self.assertIs(source._cache[key], entry)

    def test_panel_isolation_and_retained_export(self):
        from datetime import date
        from types import SimpleNamespace
        import csv
        import json
        import time
        from token_panel import snapshot_token_export, format_token_export, default_folder
        from star_controller import StarController
        app = QApplication.instance() or QApplication([])
        pet = QWidget()
        pet.preferences = None
        dialog = TokenDialog(pet)
        self.addCleanup(dialog.shutdown)
        star = SimpleNamespace(token=dialog, demo=True)
        self.primary.mkdir()
        fixture(self.primary / "one.db", seconds=int(time.time()))
        data = source.audit(self.primary)
        dialog.loaded(data)
        dialog.loaded(dict(data, failed=2, read=0))
        self.assertIn("2 个库", dialog.status.text())
        self.assertIn(data["scanned_at"].replace("T", " "), dialog.status.text())
        self.assertIn("完整", dialog.completeness.text())
        self.assertEqual(StarController.today(star), 17)
        for n in (7, 30):
            snap = snapshot_token_export(dialog.data, n, date.today())
            parsed = json.loads(format_token_export(snap, "json"))
            self.assertTrue(parsed["complete"])
            self.assertEqual(parsed["totals"]["input"]["sum"], 17)
            self.assertEqual(list(csv.reader(format_token_export(snap, "csv").splitlines()))[-1][2], "17")
        # First-time partial result carries explicit completeness in JSON & persists after export.
        partial_dialog = TokenDialog(pet)
        self.addCleanup(partial_dialog.shutdown)
        partial_dialog.show()
        partial_data = dict(data, failed=1, files=2, read=1)
        partial_dialog.loaded(partial_data)
        snap = snapshot_token_export(partial_dialog.data, 7, date.today())
        self.assertFalse(snap["complete"])
        self.assertEqual(snap["failed"], 1)
        export_path = self.primary / "partial.json"
        with patch("token_panel.QFileDialog.getSaveFileName", return_value=(str(export_path), "JSON (*.json)")):
            partial_dialog.export()
        self.assertIn("部分结果", partial_dialog.completeness.text())
        self.assertIn("部分结果", partial_dialog.status.text())
        self.assertFalse(json.loads(export_path.read_text(encoding="utf-8"))["complete"])
        export_path.unlink()
        # Switching folder cancels queued default Scan so running old task never touches real discovery.
        with patch("token_panel.QThreadPool") as pool, \
                patch.object(source, "discover_sources", wraps=source.discover_sources) as discover, \
                patch.object(source, "_discover", wraps=source._discover) as raw_discover:
            StarController.scan(star)
            pool.globalInstance.assert_not_called()
            dialog.scan()
            old = pool.globalInstance.return_value.start.call_args.args[0]
            dialog.folder = default_folder()
            self.assertTrue(old.cancelled.is_set())
            self.assertIsNone(StarController.today(star))
            self.assertFalse(dialog.export_btn.isEnabled())
            self.assertNotEqual(dialog._sequence, old.sequence)
            source.clear_cache()
            # Run queued old scan WITHOUT mocking token_panel.audit: must do zero discovery & zero cache writes.
            old.run()
            discover.assert_not_called()
            raw_discover.assert_not_called()
            self.assertFalse(source._cache)
            dialog.scan()
            current = pool.globalInstance.return_value.start.call_args.args[0]
            with patch("token_panel.audit", return_value=data) as audit:
                current.run()
                audit.assert_called_with(default_folder(), current.cancelled)
            dialog.folder = self.primary
            dialog.scan()
            pool.globalInstance.return_value.start.call_args.args[0].run()
            dialog.collect_scan()
            discover.assert_not_called()
            self.assertEqual(StarController.today(star), 17)

    def test_drive_type_and_junction_security_boundaries(self):
        import os
        import subprocess
        # Reject mapped network / unknown drives and unsafe junction targets before filesystem access.
        self.primary.mkdir()
        fixture(self.primary / "a.db")
        with patch.object(source, "_drive_type", return_value=4), \
                patch.object(Path, "lstat", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                source._check_local_path(self.primary, expect_dir=True)
            self.assertEqual(source.audit(self.primary)["failed"], 1)
        for bad_target in ("", r"\\server\share\g", r"\\?\UNC\server\share\g",
                           r"\\?\Volume{00000000-0000-0000-0000-000000000000}\g",
                           r"\\.\PhysicalDrive0", r"..\rel", r"rel\path"):
            with self.assertRaises(ValueError):
                source._parse_junction_target(bad_target)
        # Cold read must discard if file identity (dev/ino) swaps during read, while WAL write stays valid.
        orig_sig = source._signature
        read_fn = source._read_candidates

        def swap_during_read(path, cancelled=None):
            rows = read_fn(path, cancelled)
            other = path.with_name("swap.tmp")
            fixture(other, amount=99)
            other.replace(path)
            return rows

        source.clear_cache()
        with patch.object(source, "_read_candidates", side_effect=swap_during_read):
            res = source.audit(self.primary, now=MIDNIGHT)
        self.assertEqual((res["read"], res["failed"]), (0, 1))
        self.assertFalse(source._cache)

        if os.name != "nt":
            return
        # Real Windows directory junction (0xA0000003) tests:
        base = self.primary.parent
        phys1 = base / "phys1"
        phys2 = base / "phys2"
        (phys1 / "antigravity" / "conversations").mkdir(parents=True)
        (phys2 / "antigravity" / "conversations").mkdir(parents=True)
        fixture(phys1 / "antigravity" / "conversations" / "p1.db", "t1", 41, seconds=MIDNIGHT)
        fixture(phys2 / "antigravity" / "conversations" / "p2.db", "t2", 53, seconds=MIDNIGHT + 1)
        junc = base / "home" / ".gemini"
        junc.parent.mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(phys1)], check=True, capture_output=True)
        self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(junc)], capture_output=True))
        logical_primary = junc / "antigravity" / "conversations"
        self.session.mkdir(parents=True)
        fixture(self.db, "t_orca", 19, seconds=MIDNIGHT + 2)
        # 1) Strict ancestor .gemini junction works in both multi-source and single-source + read_one, cold == warm.
        res1 = source.audit_sources(logical_primary, self.orca, now=MIDNIGHT)
        self.assertEqual((res1["read"], res1["failed"], res1["input"]), (2, 0, 60))
        self.assertEqual(source.audit_sources(logical_primary, self.orca, now=MIDNIGHT), res1)
        self.assertEqual(source.audit_sources(logical_primary, self.orca, now=MIDNIGHT, use_cache=False), res1)
        self.assertEqual(source.audit(logical_primary, now=MIDNIGHT)["input"], 41)
        self.assertEqual(source.aggregate(source.read_one(logical_primary / "p1.db", MIDNIGHT))["input"], 41)
        # 2) Missing st_reparse_tag or non-Windows rejects the exception.
        orig_lstat = Path.lstat

        def no_tag(path):
            st = orig_lstat(path)
            if path == junc:
                return Mock(st_mode=st.st_mode, st_file_attributes=st.st_file_attributes,
                            st_dev=st.st_dev, st_ino=st.st_ino)
            return st

        with patch.object(Path, "lstat", no_tag):
            fail_res = source.audit_sources(logical_primary, self.orca, now=MIDNIGHT)
        self.assertEqual((fail_res["read"], fail_res["failed"]), (1, 1))
        # Root failure on primary must evict primary cache entries across physical paths while preserving orca!
        cached_sources = {meta[1] for meta in source._cache_meta.values() if meta[0][0] == "multi"}
        self.assertEqual(cached_sources, {"orca"})
        # 3) Non-.gemini ancestor junction, root leaf junction, and 2-hop chained junction are ALL rejected.
        non_gem = base / "home" / "other"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(non_gem), str(phys1)], check=True, capture_output=True)
        self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(non_gem)], capture_output=True))
        self.assertEqual(source.audit(non_gem / "antigravity" / "conversations", now=MIDNIGHT)["failed"], 1)
        leaf_junc = base / "leaf_conv"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(leaf_junc),
                        str(phys1 / "antigravity" / "conversations")], check=True, capture_output=True)
        self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(leaf_junc)], capture_output=True))
        self.assertEqual(source.audit(leaf_junc, now=MIDNIGHT)["failed"], 1)
        hop2_outer = base / "hop2" / ".gemini"
        hop2_outer.parent.mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(hop2_outer), str(junc)], check=True, capture_output=True)
        self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(hop2_outer)], capture_output=True))
        self.assertEqual(source.audit(hop2_outer / "antigravity" / "conversations", now=MIDNIGHT)["failed"], 1)
        # 4) Redirect .gemini junction to phys2: cold/warm reflect phys2 and old phys1 cache is evicted.
        subprocess.run(["cmd", "/c", "rmdir", str(junc)], check=True, capture_output=True)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(phys2)], check=True, capture_output=True)
        res2 = source.audit_sources(logical_primary, self.orca, now=MIDNIGHT)
        self.assertEqual((res2["read"], res2["failed"], res2["input"]), (2, 0, 72))
        self.assertEqual(source.audit_sources(logical_primary, self.orca, now=MIDNIGHT, use_cache=False), res2)
        phys_cached = {meta[2] for meta in source._cache_meta.values() if meta[0][0] == "multi"}
        self.assertIn(phys2 / "antigravity" / "conversations" / "p2.db", phys_cached)
        self.assertNotIn(phys1 / "antigravity" / "conversations" / "p1.db", phys_cached)
        # 5) Mid-scan junction redirect forces discard and evicts primary without counting read.
        def redirect_mid_read(path, cancelled=None):
            rows = read_fn(path, cancelled)
            if path.name == "p2.db":
                subprocess.run(["cmd", "/c", "rmdir", str(junc)], check=True, capture_output=True)
                subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(phys1)], check=True, capture_output=True)
            return rows

        with patch.object(source, "_read_candidates", side_effect=redirect_mid_read):
            res3 = source.audit_sources(logical_primary, self.orca, now=MIDNIGHT, use_cache=False)
        self.assertEqual((res3["read"], res3["failed"], res3["input"]), (1, 1, 19))

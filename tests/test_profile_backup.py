import json
import os
from datetime import date
from unittest.mock import Mock, patch

import profile_backup as b
from test_placement import PetFixture


class BackupTests(PetFixture):
    def setUp(self):
        super().setUp()
        self.c = self.pet.controls
        self.d = self.c.settings
        self.path = self.prefs.path.with_name("backup.json")
        b.export(self.c, self.path)
        self.raw = self.path.read_bytes()
        self.sections = b.decode(self.raw)["sections"]

    def test_roundtrip(self):
        self.prefs.save_interaction("double_click", "chat")
        self.prefs.options = b.replace(self.prefs.options, quota_group="KEEP")
        self.prefs.chat_presets = ("SECRET",)
        b.export(self.c, self.path)
        for sentinel in (b"KEEP", b"SECRET", b"quota_group", b"placement", b"chat_presets"):
            self.assertNotIn(sentinel, self.path.read_bytes())
        p = b.Preview(self.d, self.raw)
        self.path.write_bytes(b"invalid")
        self.c.focus_session.command(self.c.focus_session.state.start, "专注", 25)
        deadline = self.c.focus_session.state.deadline
        p.confirm()
        self.assertEqual(self.c.focus_session.state.deadline, deadline)
        self.assertEqual(self.prefs.options.quota_group, "KEEP")
        self.assertEqual(self.prefs.chat_presets, ("SECRET",))
        self.assertEqual(self.prefs.double_click, "none")

    def test_strict(self):
        for raw in (self.raw + b" " * b.LIMIT, b'{"x":1,"x":2}', b'{"x":Infinity}', b'{"x":NaN}',
                    self.raw.replace(b'"version": 1', b'"version": true')):
            with self.assertRaises(ValueError):
                b.decode(raw)
        for name, extra in (("memory_book", dict(day="2-03")), ("focus", dict(total_sessions=True)),
                            ("preferences", dict(url="secret")), ("companion", dict(key="secret"))):
            with self.assertRaises(ValueError):
                b.encode({name: self.sections[name] | extra}, "2.4.0")
        with self.assertRaises(ValueError):
            b.encode({}, "2.4.0")

    def test_paths(self):
        self.prefs.save(self.prefs.options)
        alias = self.path.with_name("alias")
        os.link(self.prefs.path, alias)
        for path in (self.prefs.path, alias, self.path.parent):
            with self.assertRaises(ValueError):
                b.export(self.c, path)
        with patch("profile_backup.stat.S_ISLNK", return_value=True):
            with self.assertRaises(ValueError):
                b.read_limited(self.path)

    def test_partial_and_stale(self):
        store = self.c.focus_session.store
        store.today = lambda: date(2026, 12, 31)
        data = dict(version=1, total_minutes=10, total_sessions=2,
                    daily={k: dict(sessions=1, minutes=5) for k in ("2026-10-03", "2027-01-01")})
        preview = b.Preview(self.d, b.encode(dict(focus=data), "2.4.0"))
        store.today = lambda: date(2027, 1, 1)
        self.prefs.save_focus_goal(25)
        preview.confirm()
        self.assertEqual(store.data["total_sessions"], 2)
        self.assertEqual(list(store.data["daily"]), ["2027-01-01"])
        self.assertEqual(self.prefs.focus_goal, 25)
        preview = b.Preview(self.d, self.raw)
        self.pet.book.revision += 1
        with self.assertRaises(b.RestoreError):
            preview.confirm()

    def test_rollback(self):
        self.pet.book.path.write_bytes(b"damaged")
        self.pet.book.read_failed = True
        with self.assertRaises(ValueError):
            b.export(self.c, self.path)
        self.prefs.save_interaction("middle_click", "chat")
        for target in b.stores(self.c):
            p = b.Preview(self.d, self.raw)
            write = b.write_section

            def fail(store, name, data):
                write(store, name, data)
                if name == target:
                    raise OSError

            with patch.object(b, "write_section", fail), self.assertRaises(b.RestoreError):
                p.confirm()
            self.assertEqual(b.snapshot(self.c, p.names), p.before)
        with patch.object(b, "write_section", side_effect=OSError), patch.object(
                b, "undo", side_effect=OSError), self.assertRaisesRegex(b.RestoreError, "回滚失败"):
            b.Preview(self.d, self.raw).confirm()
        b.Preview(self.d, self.raw).confirm()
        self.assertFalse(self.pet.book.read_failed)

    def test_hotkeys(self):
        m = self.c.hotkeys = Mock(recording=False, active={})
        m.restore.return_value = ""
        self.sections["preferences"]["hotkeys_enabled"] = True
        raw = b.encode(self.sections, "2.4.0")
        for error in ("注销失败 (1409)", "注册失败 (5)", "注册失败 (1409)"):
            m.conflicts = {"find_pet": error}
            m.errors = {"find_pet": ("release" if "注销" in error else "bind", 5 if "(5)" in error else 1409)}
            m.apply.return_value = error
            p = b.Preview(self.d, raw)
            if error == "注册失败 (1409)":
                p.confirm()
            else:
                with self.assertRaises(b.RestoreError):
                    p.confirm()
        self.assertEqual(m.restore.call_count, 2)

    def test_overflow_guard_and_refresh_error(self):
        import companion_state
        huge = dict(self.sections["companion"], total_points=10 ** 400)
        with self.assertRaises(ValueError):
            b.encode(dict(companion=huge), "2.4.0")
        huge_focus = dict(self.sections["focus"], total_minutes=10 ** 400)
        with self.assertRaises(ValueError):
            b.encode(dict(focus=huge_focus), "2.4.0")
        snap = companion_state.CompanionSnapshot(
            first_met_date="2026-12-31", active_days=("2026-12-31",),
            total_points=10 ** 400, daily_points_date=None, daily_points_earned=0,
            interactions={k: 0 for k in companion_state.INTERACTION_KINDS}, milestones={},
        )
        progress = companion_state.stage_progress(snap)
        self.assertGreaterEqual(progress.ratio, 0.5)
        self.pet.companion.snapshot = snap
        self.c.open_companion()
        self.c.companion.refresh()
        self.c.companion.close()
        self.c.companion = None
        self.c.open_companion()
        self.c.companion.close()
        p = b.Preview(self.d, self.raw)
        with patch.object(self.d, "refresh_restored", side_effect=RuntimeError("boom")):
            with self.assertRaisesRegex(b.RestoreError, "数据已写入"):
                p.confirm()

    def test_pref_rollback_external_ini_and_stale_dialogs(self):
        from PySide6.QtCore import QSettings
        from pet_preferences import Preferences
        self.prefs.save_interaction("double_click", "chat")
        self.prefs.save_focus_goal(60)
        for method in ("save", "save_focus_goal", "save_quota_alerts", "save_hotkeys", "save_interaction"):
            p = b.Preview(self.d, self.raw)
            with patch.object(self.prefs, method, return_value=False):
                with self.assertRaises(b.RestoreError):
                    p.confirm()
            self.assertEqual(Preferences(self.prefs.path).double_click, "chat")
            self.assertEqual(Preferences(self.prefs.path).focus_goal, 60)
            store = QSettings(str(self.prefs.path), QSettings.IniFormat)
            self.assertFalse(store.contains("interaction/middle_click"))

        # External disk edit while memory still matches backup must still write backup to disk.
        self.prefs.save_interaction("double_click", "none")
        ext = QSettings(str(self.prefs.path), QSettings.IniFormat)
        ext.setValue("interaction/double_click", "quota")
        ext.setValue("hotkeys/state", json.dumps({"enabled": True, "bindings": self.prefs.hotkeys}))
        ext.sync()
        p = b.Preview(self.d, self.raw)
        p.confirm()
        reloaded = Preferences(self.prefs.path)
        self.assertEqual(reloaded.double_click, "none")
        self.assertFalse(reloaded.hotkeys_enabled)

        # Open book confirmation, chat naming dialog and legacy preview are invalidated on restore.
        self.c.open_book()
        self.c.book.clear_book()
        book_confirm = self.c.book._confirm
        self.assertIsNotNone(book_confirm)
        self.c.open_chat()
        self.c.chat.url.setText("https://api.example.com/v1")
        self.c.chat.model.setText("demo")
        self.c.chat.save_preset.click()
        name_dlg = self.c.chat._name_dialog
        self.assertIsNotNone(name_dlg)
        legacy_preview = self.d.open_import_preview({"theme": "light"})
        legacy_preview.show()
        self.app.processEvents()
        session = self.c.focus_session
        now = [100.0]
        session.state.clock = lambda: now[0]
        session.notify = Mock()
        self.assertTrue(session.state.start("专注", 25, paired=False, now=now[0]))
        p = b.Preview(self.d, self.raw)
        now[0] += 25 * 60 + 1
        with self.assertRaises(b.RestoreError):
            p.confirm()
        self.assertIsNone(session.state.kind)
        p2 = b.Preview(self.d, self.raw)
        p2.confirm()
        self.assertFalse(book_confirm.isVisible())
        self.assertFalse(name_dlg.isVisible())
        self.assertFalse(legacy_preview.isVisible())

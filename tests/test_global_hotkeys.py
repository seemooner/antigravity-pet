import ctypes as ct
import os
import unittest
import subprocess
import sys
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from global_hotkeys import DEFAULTS, MSG, HotkeyManager, Windows, normalize, parse
from pet_preferences import Preferences
from test_placement import PetFixture


class Hotkeys(PetFixture):
    def setUp(self):
        super().setUp()
        self.c = self.pet.controls
        self.assertIsNone(self.c.hotkeys)
        self.pet.start_desktop()
        self.backend = Mock()
        self.backend.bind.return_value = self.backend.release.return_value = None
        self.manager = self.c.hotkeys = HotkeyManager(self.c, self.backend)
        self.keys = dict.fromkeys(DEFAULTS, "")
        self.keys["find_pet"] = "Ctrl+Alt+Shift+F11"

    def test_validation(self):
        self.assertEqual(parse("alt+ctrl+space"), ("Ctrl+Alt+Space", 3, 32))
        for bad in ("Ctrl+P", "Ctrl+Ctrl+P", "Ctrl+Alt+Win+P", "Ctrl+Shift+F12", "Alt+Shift+F0"):
            with self.assertRaises(ValueError):
                parse(bad)
        with self.assertRaises(ValueError):
            normalize(dict(DEFAULTS, open_chat="alt+ctrl+shift+p"))
        self.assertEqual((ct.sizeof(MSG), MSG.wParam.offset, MSG.lParam.offset), (48, 16, 24))

    def test_partial_and_recovery(self):
        m = self.manager
        self.backend.bind.side_effect = [1409, None, 5, None]
        m.apply(True, DEFAULTS, startup=True)
        self.assertEqual(set(m.active), {"find_pet", "open_chat"})
        self.assertIn("1409", m.conflicts["toggle_visibility"])
        self.assertIn("5", m.conflicts["focus_toggle"])
        self.backend.bind.side_effect = [1409, 5, None]
        error = m.apply(True, self.keys)
        self.assertIn("恢复失败", error)
        self.assertIn("找回桌宠", error)
        self.assertEqual(set(m.active), {"open_chat"})
        self.backend.release.return_value = 5
        with self.assertLogs(level="ERROR"):
            self.assertIn("5", m.close())
        self.assertTrue(m.ids)
        self.backend.release.return_value = None
        m.close()
        self.assertFalse(m.ids)

    def test_native_filter(self):
        m = self.manager
        m.apply(True, self.keys)
        ident = next(iter(m.ids))
        param = (122 << 16) | 7
        callback = self.c.find_pet = Mock()

        def send(hwnd=0, code=0x312, number=ident, value=param, tag=b"windows_generic_MSG"):
            msg = MSG(hwnd, code, number, value)
            return m.nativeEventFilter(tag, ct.addressof(msg))

        for args in ((1,), (0, 1), (0, 0x312, 1), (0, 0x312, ident, 5)):
            self.assertFalse(send(*args))
        self.assertFalse(send(tag=b"foreign"))
        self.assertTrue(send())
        self.c._fullscreen_probe = lambda hwnd: True
        self.c.poll_fullscreen()
        snapshot = self.c.yield_snapshot
        self.assertTrue(send())
        self.assertEqual(snapshot, self.c.yield_snapshot)
        self.c._fullscreen_probe = lambda hwnd: False
        self.c.poll_fullscreen()
        self.app.processEvents()
        callback.assert_not_called()
        self.assertTrue(send(tag=b"windows_dispatcher_MSG"))
        self.app.processEvents()
        callback.assert_called_once()
        send()
        m.record(True)
        m.record(False)
        self.app.processEvents()
        callback.assert_called_once()
        self.assertFalse(send())

    def test_execute_gate(self):
        m = self.manager
        m.apply(True, self.keys)
        ident = next(iter(m.ids))
        msg = MSG(0, 0x312, ident, m.ids[ident][2])
        callback = self.c.find_pet = Mock()
        for block in ("modal", "rebind", "close"):
            self.assertTrue(m.nativeEventFilter(b"windows_generic_MSG", ct.addressof(msg)))
            if block == "modal":
                modal = QDialog(self.pet)
                modal.setModal(True)
                modal.show()
            elif block == "rebind":
                m.apply(False, self.keys)
                m.apply(True, self.keys)
                msg.wParam = next(iter(m.ids))
            else:
                m.close()
            self.app.processEvents()
            callback.assert_not_called()
            if block == "modal":
                modal.reject()

    def test_record_restore_conflict(self):
        self.prefs.save_hotkeys(True, self.keys)
        self.manager.apply(True, self.keys)
        dialog = self.draft()
        dialog.enable_keys.setChecked(True)
        for name, combo in self.keys.items():
            dialog.edits[name].set_combo(combo)
        dialog.tabs.setCurrentIndex(1)
        dialog.edits["find_pet"].click()
        self.backend.bind.return_value = 1409
        dialog.reject()
        self.assertFalse(self.manager.recording)
        self.assertIn("1409", dialog.key_status.text())
        self.assertFalse(self.manager.active)

        # Explicit retry button recovers once blocker exits.
        dialog.open_current()
        dialog.tabs.setCurrentIndex(1)
        self.assertTrue(dialog.retry_keys.isEnabled())
        self.backend.bind.return_value = None
        dialog.retry_keys.click()
        self.assertEqual(self.manager.active, {"find_pet": "Ctrl+Alt+Shift+F11"})
        self.assertFalse(self.manager.conflicts)
        self.assertFalse(dialog.retry_keys.isEnabled())

        # Unchanged save also retries after a conflict clears.
        dialog.edits["find_pet"].click()
        self.backend.bind.return_value = 1409
        dialog.set_recorder(None)
        self.assertFalse(self.manager.active)
        self.backend.bind.return_value = None
        dialog.commit()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.manager.active, {"find_pet": "Ctrl+Alt+Shift+F11"})
        self.assertFalse(self.manager.conflicts)

    def test_focus_toggle_stale_stage(self):
        session = self.c.focus_session
        now = [200.0]
        session.state.clock = lambda: now[0]
        session.notify = Mock()
        keys = dict.fromkeys(DEFAULTS, "")
        keys["focus_toggle"] = "Ctrl+Alt+Shift+F11"
        self.assertEqual(self.manager.apply(True, keys), "")
        ident = next(iter(self.manager.ids))
        msg = MSG(0, 0x312, ident, self.manager.ids[ident][2])

        for yielded in (False, True):
            self.c._fullscreen_probe = lambda hwnd, flag=yielded: flag
            self.c.poll_fullscreen()
            self.assertEqual(self.c.fullscreen_controller.yielded, yielded)

            # Focus settles into paired rest before queued hotkey callback runs.
            session.command(session.state.cancel)
            self.assertTrue(session.state.start("专注", 25, paired=True, now=now[0]))
            self.assertTrue(self.manager.nativeEventFilter(b"windows_generic_MSG", ct.addressof(msg)))
            now[0] += 25 * 60 + 1
            session.advance()
            self.assertEqual(session.state.kind, "休息")
            self.app.processEvents()
            self.assertEqual(session.state.kind, "休息")
            self.assertIsNotNone(session.state.deadline)
            self.assertEqual(session.state.held, 0)

            # Unpaired focus settles to idle (same generation) before queued hotkey callback runs.
            session.command(session.state.cancel)
            self.assertTrue(session.state.start("专注", 25, paired=False, now=now[0]))
            gen = session.state.generation
            self.assertTrue(self.manager.nativeEventFilter(b"windows_generic_MSG", ct.addressof(msg)))
            now[0] += 25 * 60 + 1
            session.advance()
            self.assertIsNone(session.state.kind)
            self.assertEqual(session.state.generation, gen)
            self.app.processEvents()
            self.assertIsNone(session.state.kind)

        self.c._fullscreen_probe = lambda hwnd: False
        self.c.poll_fullscreen()

    def test_visibility(self):
        self.c.trigger_hotkey("toggle_visibility")
        self.assertTrue(self.pet.isVisible())
        self.pet.showMinimized()
        self.c.trigger_hotkey("toggle_visibility")
        self.assertFalse(self.pet.isMinimized())
        self.c.toggle_visibility()
        self.c.open_chat = Mock()
        self.c.trigger_hotkey("open_chat")
        self.c.open_chat.assert_not_called()
        self.c.trigger_hotkey("find_pet")
        self.assertTrue(self.pet.isVisible())
        self.c._fullscreen_probe = lambda hwnd: True
        self.c.poll_fullscreen()
        snapshot = self.c.yield_snapshot
        for name in DEFAULTS:
            self.c.trigger_hotkey(name)
        self.assertEqual(self.c.focus_session.state.duration, 25)
        self.assertFalse(self.pet.isVisible())
        self.assertEqual(snapshot, self.c.yield_snapshot)
        self.c.open_chat.assert_not_called()

    def draft(self):
        dialog = self.c.settings
        dialog.open_current()
        dialog.enable_keys.setChecked(True)
        dialog.double_click.setCurrentIndex(1)
        dialog.middle_click.setCurrentIndex(2)
        dialog.theme.setCurrentIndex(1)
        return dialog

    def test_commit(self):
        dialog = self.draft()
        before = self.prefs.settings_snapshot()
        self.backend.bind.side_effect = [None, 1409, None, None]
        with patch.object(self.prefs, "_save_key") as write, patch("login_start.configure") as login:
            dialog.commit()
            self.assertIn("1409", dialog.error.text())
            write.assert_not_called()
            login.assert_not_called()
        self.backend.bind.side_effect = None
        for method in ("save_interaction", "save_hotkeys", "save"):
            with patch.object(self.prefs, method, return_value=False):
                dialog.commit()
            self.assertTrue(dialog.isVisible())
            self.assertFalse(self.manager.active)
            self.assertEqual(before, Preferences(self.prefs.path).settings_snapshot())
        dialog.installed = "isolated"
        dialog.autostart.setChecked(True)
        with patch("login_start.enabled", side_effect=[False, True]), patch(
                "login_start.configure", side_effect=[OSError("injected"), None]) as login:
            dialog.commit()
            self.assertEqual(login.call_count, 2)
        self.assertEqual(before, Preferences(self.prefs.path).settings_snapshot())
        self.assertFalse(self.manager.active)
        dialog.installed = None
        dialog.commit()
        saved = Preferences(self.prefs.path)
        self.assertEqual((saved.double_click, saved.middle_click), ("chat", "focus_toggle"))
        self.assertTrue(saved.hotkeys_enabled)
        self.assertEqual(saved.options.theme, "light")
        self.assertEqual(self.manager.active, DEFAULTS)

    def test_record(self):
        self.manager.apply(True, self.keys)
        d = self.draft()
        d.tabs.setCurrentIndex(1)
        self.app.processEvents()
        edit = d.edits["find_pet"]
        edit.click()
        self.assertFalse(self.manager.ids)
        QTest.keyClick(edit, Qt.Key_Return)
        self.assertTrue(d.isVisible())
        QTest.keyClick(edit, Qt.Key_F12, Qt.ControlModifier | Qt.AltModifier)
        self.assertTrue(self.manager.recording)
        QTest.keyClick(edit, Qt.Key_F11, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(edit.combo, "Ctrl+Alt+F11")
        self.assertTrue(self.manager.active)
        edit.click()
        QTest.keyClick(edit, Qt.Key_Tab)
        self.assertFalse(self.manager.recording)
        edit.click()
        QTest.keyClick(edit, Qt.Key_Escape)
        self.assertTrue(d.isVisible())
        self.assertTrue(self.manager.ids)
        QTest.keyClick(edit, Qt.Key_Escape)
        self.assertFalse(d.isVisible())

    def test_small_screen(self):
        d = self.draft()
        d.resize(480, 450)
        d.set_error("快捷键被占用 (1409)，请选择其他组合。" * 30)
        save = d.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
        for index, last in enumerate((d.fullscreen_yield, d.edits["open_chat"])):
            d.tabs.setCurrentIndex(index)
            self.app.processEvents()
            area = d.tabs.currentWidget()
            self.assertLessEqual(d.height(), 450)
            self.assertGreater(d.errors.verticalScrollBar().maximum(), 0)
            self.assertLessEqual(d.width(), 480)
            self.assertTrue(d.rect().contains(save.mapTo(d, save.rect().bottomRight())))
            area.verticalScrollBar().setValue(0)
            first = d.pet_size if index == 0 else d.refresh
            first.setFocus()
            reached = set()
            for _ in range(40):
                focused = QApplication.focusWidget()
                reached.add(focused)
                if focused is last:
                    self.assertTrue(area.viewport().rect().contains(last.mapTo(area.viewport(), last.rect().center())))
                if focused is save:
                    break
                QTest.keyClick(focused, Qt.Key_Tab)
                self.app.processEvents()
            self.assertIn(last, reached)
            self.assertIn(save, reached)
            self.assertGreater(area.verticalScrollBar().maximum(), 0)


def native_probe():
    """Opt-in only. Run python -B -m test_global_hotkeys --native with tests on PYTHONPATH."""
    class Keyboard(ct.Structure):
        _fields_ = [("type", ct.c_uint), ("pad", ct.c_uint), ("vk", ct.c_ushort),
                    ("scan", ct.c_ushort), ("flags", ct.c_uint), ("time", ct.c_uint),
                    ("extra", ct.c_size_t), ("tail", ct.c_uint64)]

    send = ct.WinDLL("user32", use_last_error=True).SendInput
    send.argtypes = [ct.c_uint, ct.POINTER(Keyboard), ct.c_int]
    send.restype = ct.c_uint
    assert ct.sizeof(Keyboard) == 40
    keys = [17, 18, 16, 122]
    events = (Keyboard * 8)(*[Keyboard(1, 0, vk, 0, flag)
                              for flag, seq in ((0, keys), (2, keys[::-1])) for vk in seq])
    PetFixture.setUpClass()
    fixture = PetFixture()
    fixture.setUp()
    pet = fixture.pet
    c = pet.controls
    fixture.app.setQuitOnLastWindowClosed(False)
    pet.setAttribute(Qt.WA_ShowWithoutActivating)
    pet.start_desktop()
    c.hotkeys = m = HotkeyManager(c)
    bindings = dict.fromkeys(DEFAULTS, "")
    bindings["toggle_visibility"] = "Ctrl+Alt+Shift+F11"
    calls = []
    trigger = c.trigger_hotkey

    def dispatch(name):
        calls.append(name)
        trigger(name)

    def press(count):
        assert m.active and send(8, events, 40) == 8
        QTest.qWait(180)
        assert len(calls) == count, calls
        print("callbacks", calls, "visible", pet.isVisible(), flush=True)

    c.trigger_hotkey = dispatch
    c.tray = Mock()
    try:
        child = ("from global_hotkeys import Windows; w=Windows(); "
                 "print(w.bind(91,7,122),flush=True); input(); assert not w.release(91)")
        with subprocess.Popen([sys.executable, "-B", "-c", child], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as other:
            try:
                assert other.stdout.readline().strip() == "None"
                error = m.apply(True, bindings)
                print("owner", other.pid, "client", os.getpid(), error, flush=True)
                assert "1409" in error and not m.ids
            finally:
                other.communicate("\n", timeout=5)
        assert not other.returncode
        assert not m.apply(True, bindings)
        QTest.qWait(100)
        press(1)
        assert not pet.isVisible()
        press(2)
        assert pet.isVisible()
        modal = QDialog(pet)
        modal.setModal(True)
        modal.show()
        QTest.qWait(80)
        assert QApplication.activeModalWidget() is modal
        press(2)
        modal.reject()
        QTest.qWait(120)
        assert len(calls) == 2
        pet.setWindowFlag(Qt.WindowStaysOnTopHint, False)
        pet.show()
        QTest.qWait(100)
        press(3)
        press(4)
        c._fullscreen_probe = lambda hwnd: True
        c.poll_fullscreen()
        snapshot = c.yield_snapshot
        assert snapshot and not pet.isVisible()
        press(4)
        assert c.yield_snapshot == snapshot
        bindings["focus_toggle"], bindings["toggle_visibility"] = bindings["toggle_visibility"], ""
        assert not m.apply(True, bindings)
        press(5)
        assert c.focus_session.state.duration == 25 and c.yield_snapshot == snapshot
        c._fullscreen_probe = lambda hwnd: False
        c.poll_fullscreen()
        assert pet.isVisible()
        press(6)
        assert c.focus_session.state.held
        assert send(8, events, 40) == 8
        assert not m.close()
        QTest.qWait(200)
        assert len(calls) == 6 and not m.ids
        check = Windows()
        assert not check.bind(92, 7, 122)
        assert not check.release(92)
        print("PASS modal, topmost, yield, shutdown, rebind and release")
    finally:
        m.close()
        fixture.doCleanups()


if __name__ == "__main__":
    if sys.argv[1:] == ["--native"]:
        native_probe()
    else:
        unittest.main()

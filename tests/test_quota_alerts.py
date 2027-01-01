import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from action_state import Phase
from care import Care, CarePlan
from pet_preferences import Preferences
from quota_alerts import QuotaAlerts
from quota_contract import Bucket


class Alerts(unittest.TestCase):
    def setUp(self):
        self.a = QuotaAlerts()
        self.now = datetime.now(timezone.utc)
        self.client = NS(busy=False, state=NS(status="fresh", updated_at=self.now), history=[])

    def feed(self, value, offset=0, preferred="", extra=()):
        reset = self.now + timedelta(seconds=offset) if offset is not None else None
        self.client.state.groups = {"A": (Bucket("week", value, reset),),
                                    "Gemini Pro": (Bucket("5h", value, reset), *extra)}
        return self.a.consume(self.client, preferred)

    def test_threshold_missing_reset_and_binding(self):
        self.assertIsNone(self.feed(.8))
        self.assertIn("5h", self.feed(.2))
        self.assertIsNone(self.feed(.4))
        self.assertIsNone(self.feed(.1))
        self.assertIn("恢复", self.feed(1, None))
        self.assertIsNone(self.feed(1, 200))
        self.assertIn("5h", self.feed(.2, 200))
        self.assertIsNone(self.feed(.95, 319))
        self.assertIsNone(self.feed(.2, 200))
        self.assertIn("恢复", self.feed(.95, 320))
        self.feed(.4, 320)
        self.assertIsNone(self.feed(.99, 190))

    def test_switch_history_and_failed(self):
        self.feed(.8)
        self.client.busy = True
        self.assertIsNone(self.feed(.1))
        self.client.busy = False
        self.client.state.status = "timeout"
        self.assertIsNone(self.feed(.1))
        self.client.state.status = "fresh"
        self.assertIn("5h", self.feed(.1))
        self.assertIsNone(self.feed(.7, preferred="A"))
        self.assertIsNone(self.feed(.1))
        self.assertIsNone(self.feed(.1, preferred="A"))
        self.client.history = [NS(groups={"old": ()})]
        self.assertIsNone(self.feed(.1, preferred="old"))
        self.assertEqual(self.a.windows, {})

    def test_batch_and_reappearance(self):
        high = Bucket("week", .9, self.now)
        low = Bucket("week", .1, self.now)
        self.feed(.1, extra=(high,))
        self.assertIn("week", self.feed(1, None, extra=(low,)))
        self.assertIsNone(self.feed(1, None, extra=(low,)))
        self.feed(.9)
        self.assertIsNone(self.feed(.9, extra=(low,)))

    def test_suppressed_notifications_are_consumed(self):
        from pet_v01 import Pet
        self.feed(.8)
        pet = NS(quota_client=self.client, quota_alerts=QuotaAlerts(), note=Mock(),
                 controls=NS(care=Mock()), reaction_bubble=Mock(),
                 preferences=NS(options=NS(quota_group="", theme="dark"), quota_alerts=False))
        self.client.version = "test"
        self.client.diagnostic = {}
        Pet.note_quota_state(pet)
        self.feed(.1)
        Pet.note_quota_state(pet)
        pet.preferences.quota_alerts = True
        pet.controls.care.can_nudge.return_value = False
        self.feed(1, None)
        Pet.note_quota_state(pet)
        pet.controls.care.can_nudge.return_value = True
        Pet.note_quota_state(pet)
        pet.reaction_bubble.present.assert_not_called()
        self.feed(.1, 500)
        Pet.note_quota_state(pet)
        pet.reaction_bubble.present.assert_called_once()
        self.assertFalse(pet.reaction_bubble.present.call_args.kwargs["important"])

    def test_settings(self):
        with TemporaryDirectory() as tmp:
            p = Preferences(Path(tmp) / "settings.ini")
            self.assertFalse(p.quota_alerts)
            with patch.object(QSettings, "status", return_value=QSettings.AccessError):
                self.assertFalse(p.save_quota_alerts(True))
            self.assertFalse(p.store.contains("quota/alerts"))
            self.assertTrue(p.save_quota_alerts(True))
            with patch.object(QSettings, "status", return_value=QSettings.AccessError):
                self.assertFalse(p.save_quota_alerts(False))
            p.store.sync()
            self.assertTrue(Preferences(p.path).quota_alerts)

    @patch("care.system_busy", return_value=False)
    @patch("care.datetime")
    def test_read_only_gate(self, wall, system):
        app = QApplication.instance() or QApplication([])
        wall.now.return_value.hour = 15
        p = NS(closing=False, isVisible=lambda: True, dock=None, winId=lambda: 1,
               gesture=None, machine=NS(_phase=Phase.IDLE), reaction_bubble=None, _quota_ui=None)
        care = Care.__new__(Care)
        care.plan = CarePlan(lambda: 10)
        care.controls = c = NS(pet=p, preferences=NS(options=NS(activity="standard")),
            fullscreen_controller=NS(yielded=False), focus_session=NS(state=NS(kind=None)),
            _fullscreen_probe=Mock(return_value=False), chat=None, tokens=None, companion=None,
            _settings=None, menu=None, book=None)
        before = vars(care.plan).copy()
        self.assertTrue(care.can_nudge())
        for obj, field, value in ((c.focus_session.state, "kind", "休息"), (p, "gesture", 0),
                                  (p.machine, "_phase", Phase.PLAYING), (care.plan, "mute_until", 20),
                                  (wall.now.return_value, "hour", 23), (c._fullscreen_probe, "return_value", True)):
            with patch.object(obj, field, value):
                self.assertFalse(care.can_nudge())
        self.assertEqual(vars(care.plan), before)

    def test_import_group_roundtrip_without_fresh_resets_baseline(self):
        from PySide6.QtWidgets import QComboBox, QDialogButtonBox, QWidget
        from desktop_controls import SettingsDialog

        QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            prefs = Preferences(Path(tmp) / "settings.ini")
            now = datetime.now(timezone.utc)
            client = NS(busy=False, state=NS(status="fresh", updated_at=now, groups={
                "A": (Bucket("5h", .8, now + timedelta(hours=4)),),
                "B": (Bucket("5h", .9, now + timedelta(hours=4)),),
            }), history=[])

            class FakeCard:
                def __init__(self):
                    self.groups = QComboBox()
                    self.groups.addItems(["A", "B"])
                    self.preferred_group = "A"
                    self.group = "A"

                def update_readings(self):
                    self.group = self.preferred_group

            alerts = QuotaAlerts()
            card = FakeCard()
            self.assertIsNone(alerts.consume(client, "A"))
            pet = NS(quota_alerts=alerts, quota_ui=card, quota_client=client)
            controls = NS(pet=pet, preferences=prefs, apply_options=Mock())
            parent = QWidget()
            self.addCleanup(parent.deleteLater)
            parent.controls = controls
            parent.set_error = Mock()
            parent.open_current = Mock()
            for target in ("B", "A"):
                preview = SettingsDialog.open_import_preview(parent, {"quota_group": target})
                box = preview.findChild(QDialogButtonBox)
                box.button(QDialogButtonBox.Apply).click()
                preview.deleteLater()
            # A dropped to 10% after B -> A import without any fresh refresh in between:
            # must establish baseline silently first, then alert on a real crossing.
            client.state.groups["A"] = (Bucket("5h", .1, now + timedelta(hours=4)),)
            self.assertIsNone(alerts.consume(client, "A"))
            client.state.groups["A"] = (Bucket("5h", .8, now + timedelta(hours=5)),)
            self.assertIsNone(alerts.consume(client, "A"))
            client.state.groups["A"] = (Bucket("5h", .1, now + timedelta(hours=5)),)
            self.assertIn("5h", alerts.consume(client, "A"))


from test_placement import PetFixture


class MenuAlertTests(PetFixture):
    def test_nested_alert(self):
        from PySide6.QtWidgets import QMenu
        root = menu = QMenu()
        self.pet.populate_menu(menu)
        for label in ("互动与陪伴", "作息与关怀"):
            menu = next(a for a in menu.actions() if a.text() == label).menu()
        action = next(a for a in menu.actions() if a.text() == "额度不足与恢复提醒")
        action.trigger()
        self.assertTrue(self.prefs.quota_alerts)

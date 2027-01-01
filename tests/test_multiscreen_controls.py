from unittest.mock import patch

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from test_placement import PetFixture, Screen


def position(menu):
    return next(a for a in menu.actions() if a.text() == "贴边与位置").menu()


class MultiScreenTests(PetFixture):
    def test_menu_and_move(self):
        p = self.pet
        p.show()
        others = [Screen(name, QRect(1000*i, 0, 900, 700))
                  for i, name in enumerate(["", "X", "X", "Y", "Z"], 1)]
        with patch.object(QApplication, "screens", return_value=[self.screen]):
            self.assertEqual(list(p.controls.screen_choices()), [])
        with patch.object(QApplication, "screens", return_value=[self.screen, *others]):
            menus = [QMenu(), QMenu()]
            for tray, menu in enumerate(menus):
                p.populate_menu(menu, from_tray=bool(tray))
                self.assertEqual(sum(a.isSeparator() for a in menu.actions()), 2)
                self.assertEqual(len(menu.findChildren(QMenu, options=Qt.FindDirectChildrenOnly)), 5)
                location = position(menu)
                choices = [a for a in location.actions() if a.text().startswith("移至 ")]
                self.assertEqual(len(set(a.text() for a in choices)), 4)
            p.dock_sides = ()
            menu = QMenu()
            p.populate_menu(menu)
            self.assertEqual(sum(a.isSeparator() for a in menu.actions()), 2)
            self.assertEqual(sum(a.text().startswith("移至 ") for a in position(menu).actions()), 4)
            p.hide()
            choices[1].trigger()
            self.assertTrue(p.isVisible())
            self.assertTrue(others[1].geometry().contains(p.geometry()))
            self.assertEqual(self.prefs.placement.screen, "X")
        with patch.object(p, "reconcile_screens") as reconcile:
            choices[1].trigger()
            reconcile.assert_called_once()

    def test_resize_on_staggered_edge_exits_shared_dock(self):
        p = self.pet
        p.show()
        area = self.screen.geometry()
        # 256 -> 320: center shifts down from top+150+128=278 into lower neighbor starting at top+300.
        lower = Screen("Lower", QRect(area.right() + 1, area.top() + 300, 800, 700))
        with patch.object(QApplication, "screens", return_value=[self.screen, lower]):
            p.set_pet_size(256)
            p.move(area.left() + 10, area.top() + 150)
            p.start_dock("right", self.screen)
            self.assertEqual(p.dock.side, "right")
            p.set_pet_size(320)
            self.assertIsNone(p.dock)
            self.assertEqual(self.prefs.placement.dock_side, "")
            self.assertTrue(area.contains(p.geometry()))
        # 320 -> 256: center shifts up from top+150+160=310 into upper neighbor ending at top+290.
        upper = Screen("Upper", QRect(area.right() + 1, area.top(), 800, 290))
        with patch.object(QApplication, "screens", return_value=[self.screen, upper]):
            p.move(area.left() + 10, area.top() + 150)
            p.start_dock("right", self.screen)
            self.assertEqual(p.dock.side, "right")
            p.set_pet_size(256)
            self.assertIsNone(p.dock)
            self.assertEqual(self.prefs.placement.dock_side, "")
            self.assertTrue(area.contains(p.geometry()))

    def test_shortcut_menu_delayed_and_offset(self):
        p = self.pet
        p.show()
        area = self.screen.geometry()
        other = Screen("X", QRect(area.right()+1, area.top(), 800, 250))
        with patch.object(QApplication, "screens", return_value=[self.screen, other]):
            p.move(10, -500)
            self.assertIn("right", p.dock_edges(self.screen))
            with patch.object(p, "interrupt_ambient", side_effect=AssertionError):
                QTest.keyClick(p, Qt.Key_R)
                menu = QMenu()
                p.populate_menu(menu, from_tray=True)
                self.assertNotIn("停靠右侧", [a.text() for a in position(menu).actions()])
                p.drop_target = "right", self.screen
                p.update_frame()
                self.assertIsNone(p.dock)
                self.assertEqual(self.prefs.placement.dock_side, "")
            p.move(10, area.bottom()-260)
            QTest.keyClick(p, Qt.Key_R)
            self.assertEqual(p.dock.side, "right")
            p.controls.move_to_screen(other)
            self.assertIsNone(p.dock)
            self.assertEqual(self.prefs.placement.screen, "X")

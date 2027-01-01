from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu
from test_placement import PetFixture


def child(menu, label):
    return next(a for a in menu.actions() if a.text() == label).menu()


class MenuTests(PetFixture):
    def build(self):
        menu = QMenu(self.pet)
        self.pet.populate_menu(menu)
        for group in [menu, *menu.findChildren(QMenu)]:
            items = group.actions()
            self.assertTrue(items and not items[0].isSeparator() and not items[-1].isSeparator())
            self.assertFalse(any(a.isSeparator() and b.isSeparator() for a, b in zip(items, items[1:])))
            self.assertTrue(group.testAttribute(Qt.WA_TranslucentBackground))
            for flag in (Qt.FramelessWindowHint, Qt.NoDropShadowWindowHint):
                self.assertTrue(group.windowFlags() & flag)
            self.assertEqual(group.styleSheet(), menu.styleSheet())
        return menu

    def test_matrix(self):
        p = self.pet
        c = p.controls
        p.show()
        with patch.object(c, "tray", Mock()):
            menu = self.build()
            self.assertEqual([a.text() for a in menu.actions()],
                             ["猫娘闲聊", "专注陪伴", "外观", "", "额度与统计", "互动与陪伴", "贴边与位置",
                              "", "桌宠设置", "隐藏桌宠", "退出桌宠"])
            self.assertIsNone(c._settings)
            p.hide()
            hidden = self.build()
            self.assertNotIn("手动动作", [a.text() for a in child(hidden, "互动与陪伴").actions()])
            self.assertIn("显示桌宠", [a.text() for a in hidden.actions()])
        with patch.object(p, "controls", None), patch.object(p, "has_quota", False):
            self.assertEqual([a.text() for a in self.build().actions()], ["退出桌宠"])
        p.show()
        with patch.object(c, "screen_choices", return_value=[]), patch.object(
                p, "dock_edges", return_value={"left", "right"}):
            self.assertNotIn("贴边与位置", [a.text() for a in self.build().actions()])
            p.dock_sides = ()
            menu = self.build()
            self.assertNotIn("手动动作", [a.text() for a in child(menu, "互动与陪伴").actions()])

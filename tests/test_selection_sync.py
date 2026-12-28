"""需求：名单与照片上的标记一一对应、选中态双向联动（offscreen，不联网、不导出）。

覆盖：
- 点右侧「已标记」姓名 → 照片自动选中对应框（放大时滚动可见），不改绑、不产生撤销记录
- 点照片上的姓名标签 → 名单选中同一个人；点框同理
- 点未标注框 / 画布空白 → 名单清空选中
- 未使用姓名仍是「关联到当前框」；已用姓名改绑走拖拽显式路径
- 撤销、改名、切换照片后两侧选中态依旧一致

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.roster import parse_roster
from app.ui.main_window import MainWindow


def make_image(path: Path) -> Path:
    ok, buffer = cv2.imencode(".jpg", np.full((480, 640, 3), 210, dtype=np.uint8))
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class SelectionSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        base = Path(self.tmp.name)
        img1 = make_image(base / "合影1.jpg")
        img2 = make_image(base / "合影2.jpg")
        self.root = base / "活动"
        p = Project.create(self.root, "活动", [str(img1), str(img2)],
                           parse_roster("张伟\n李娜\n王强\n赵敏"))
        # 每张照片一份名单：第一张带 3 个已标记框 + 2 个未标注框
        p.photos[0].roster_ids = [person.id for person in p.roster]
        p.photos[0].boxes = [
            Box("b1", 20, 20, 80, 80, "n1"),
            Box("b2", 160, 20, 80, 80, "n2"),
            Box("b3", 300, 20, 80, 80, "n3"),
            Box("b4", 20, 180, 80, 80, None),
            Box("b5", 160, 180, 80, 80, None),
        ]
        p.photos[1].roster_ids = []
        p.save()
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.root))
        self.window.show()
        QApplication.processEvents()
        self.panel = self.window.roster_panel
        self.canvas = self.window.canvas

    # ---------- 辅助 ----------

    def _person_row(self, person_id: str) -> int:
        for row in range(self.panel.list_widget.count()):
            if self.panel.list_widget.item(row).data(Qt.ItemDataRole.UserRole) == person_id:
                return row
        self.fail(f"名单里找不到 {person_id}")

    def _click_roster(self, person_id: str) -> None:
        row = self._person_row(person_id)
        rect = self.panel.list_widget.visualItemRect(self.panel.list_widget.item(row))
        QTest.mouseClick(self.panel.list_widget.viewport(),
                         Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, rect.center())
        QApplication.processEvents()

    def _click_scene_item(self, item) -> None:
        point = self.canvas.mapFromScene(item.sceneBoundingRect().center())
        QTest.mouseClick(self.canvas.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)
        QApplication.processEvents()

    def _box(self, box_id: str):
        return next(it for it in self.canvas._box_items if it.box_id == box_id)

    def _assert_pair(self, box_id: str | None, person_id: str | None) -> None:
        """两侧选中态一一对应（含画布 item 与面板当前行）。"""
        self.assertEqual(self.window._selected_box_id, box_id)
        self.assertEqual(self.canvas.current_box_id(), box_id)
        self.assertEqual(self.panel.selected_person(), person_id)
        self.assertEqual(
            self.panel.list_widget.currentRow(),
            self._person_row(person_id) if person_id else -1)
        selected = [it.box_id for it in self.canvas._box_items if it.isSelected()]
        self.assertEqual(selected, [box_id] if box_id else [])

    # ---------- 名单 → 图片 ----------

    def test_click_marked_name_focuses_its_box_without_rebinding(self):
        before = self.window.project.counts()
        self.assertFalse(self.window.undo_stack.canUndo())
        self._click_roster("n2")            # 李娜已标在 b2
        self._assert_pair("b2", "n2")
        self.assertEqual(self.window.project.counts(), before)
        self.assertFalse(self.window.undo_stack.canUndo())  # 定位不是编辑，不进撤销栈
        self.assertEqual(self.window.project.photos[0].boxes[1].name_id, "n2")
        self.assertIn("李娜", self.window.statusBar().currentMessage())

    def test_click_marked_name_moves_focus_between_boxes(self):
        self._click_roster("n1")
        self._assert_pair("b1", "n1")
        self._click_roster("n3")
        self._assert_pair("b3", "n3")
        self.assertTrue(self._box("b3").isSelected())
        self.assertFalse(self._box("b1").isSelected())

    def test_focus_scrolls_box_into_view_when_zoomed(self):
        self.canvas.scale(3.0, 3.0)
        QApplication.processEvents()
        self._click_roster("n3")
        rect = self._box("b3").sceneBoundingRect()
        visible = self.canvas.mapToScene(self.canvas.viewport().rect()).boundingRect()
        self.assertTrue(visible.contains(rect.center()))
        self._assert_pair("b3", "n3")

    # ---------- 图片 → 名单 ----------

    def test_click_name_tag_selects_matching_roster_row(self):
        self._click_scene_item(self._box("b2")._tag)
        self._assert_pair("b2", "n2")
        self.assertEqual(self._box("b2")._tag.text(), "李娜")

    def test_click_box_selects_matching_roster_row(self):
        self._click_scene_item(self._box("b1"))
        self._assert_pair("b1", "n1")

    def test_click_unlabeled_box_clears_roster_selection(self):
        self._click_roster("n1")
        self._assert_pair("b1", "n1")
        self._click_scene_item(self._box("b4"))
        self._assert_pair("b4", None)

    def test_click_empty_scene_clears_both_sides(self):
        self._click_roster("n3")
        self.window.on_box_clicked("")  # 等价于点在照片空白处
        self._assert_pair(None, None)

    # ---------- 关联、改绑与刷新后的一致性 ----------

    def test_unused_name_still_assigns_to_selected_box_and_stays_in_sync(self):
        self._click_scene_item(self._box("b4"))   # 未标注框
        self._click_roster("n4")                 # 赵敏尚未使用 → 关联
        self.assertEqual(self.window.project.photos[0].boxes[3].name_id, "n4")
        self.assertEqual(self._box("b4")._tag.text(), "赵敏")
        self._assert_pair("b4", "n4")

    def test_clicking_marked_name_with_other_box_selected_does_not_rebind(self):
        self._click_scene_item(self._box("b4"))
        self._assert_pair("b4", None)
        self._click_roster("n1")   # 已标记姓名：定位，而不是改绑到 b4
        self.assertEqual(self.window.project.photos[0].boxes[0].name_id, "n1")
        self.assertIsNone(self.window.project.photos[0].boxes[3].name_id)
        self._assert_pair("b1", "n1")

    def test_rebind_via_drag_keeps_pair_in_sync(self):
        self.window.on_name_dropped("b4", "n2")  # 拖拽改绑李娜到 b4
        self.assertEqual(self.window.project.photos[0].boxes[3].name_id, "n2")
        self.assertEqual(self.window.project.photos[0].boxes[1].name_id, None)
        self._assert_pair("b4", "n2")

    def test_undo_restores_pair_in_sync(self):
        self._click_scene_item(self._box("b4"))
        self._click_roster("n4")
        self._assert_pair("b4", "n4")
        self.window.undo_stack.undo()
        self.assertIsNone(self.window.project.photos[0].boxes[3].name_id)
        self._assert_pair("b4", None)

    def test_switch_photo_clears_both_sides(self):
        self._click_roster("n2")
        self._assert_pair("b2", "n2")
        self.window.photo_list.setCurrentRow(1)
        QApplication.processEvents()
        self.assertIsNone(self.panel.selected_person())
        self.assertEqual(self.panel.list_widget.currentRow(), -1)
        self.assertIsNone(self.canvas.current_box_id())

    def test_panel_select_person_is_signal_silent(self):
        """程序联动选中行时不应反触发 name_selected 造成回环。"""
        seen: list[str] = []
        self.panel.name_selected.connect(seen.append)
        self.panel.select_person("n3")
        self.assertEqual(seen, [])
        self.assertEqual(self.panel.selected_person(), "n3")
        self.panel.select_person(None)
        self.assertEqual(self.panel.list_widget.currentRow(), -1)


if __name__ == "__main__":
    unittest.main()

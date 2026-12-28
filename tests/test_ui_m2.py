"""M2 GUI 交互单测（offscreen，不弹真实窗口、不联网）。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.roster import parse_roster
from app.ui.main_window import MainWindow


def make_image(path: Path, width: int = 640, height: int = 480) -> Path:
    img = np.full((height, width, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class M2GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)  # 后加先执行：先释放日志句柄再删临时目录
        base = Path(self.tmp.name)
        img1 = make_image(base / "IMG_001.jpg")
        img2 = make_image(base / "IMG_002.jpg")
        self.root = base / "活动"
        p = Project.create(self.root, "活动", [str(img1), str(img2)],
                           parse_roster("张伟\n李娜\n王强"))
        p.photos[0].boxes = [Box("b1", 10, 10, 50, 50),
                             Box("b2", 80, 10, 50, 50)]
        p.photos[1].boxes = [Box("b3", 20, 20, 60, 60)]
        p.save()
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.root))

    def project_json(self) -> dict:
        return json.loads((self.root / "project.json").read_text(encoding="utf-8"))

    def test_assign_undo_redo_and_autosave(self):
        w = self.window
        w.on_box_clicked("b1")
        w.assign_name("n1")
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n1")
        self.assertEqual(self.project_json()["photos"][0]["boxes"][0]["name_id"], "n1")
        self.assertIn("已标 1", w.status_label.text())
        self.assertTrue(w.act_clear.isEnabled())
        w.undo_stack.undo()
        self.assertIsNone(w.project.photos[0].boxes[0].name_id)
        self.assertIsNone(self.project_json()["photos"][0]["boxes"][0]["name_id"])
        w.undo_stack.redo()
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n1")
        self.assertEqual(len(w.canvas._box_items), 2)

    def test_rebind_clear_and_no_guess(self):
        w = self.window
        w.on_box_clicked("b1")
        w.assign_name("n1")
        w.assign_name("n2")  # 改绑
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n2")
        w.clear_association()
        self.assertEqual(w.project.counts(), (0, 3, 3))
        self.assertIn("未标 3", w.status_label.text())
        w.undo_stack.undo()
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n2")

    def test_no_box_selected_does_not_guess(self):
        w = self.window
        w.assign_name("n1")
        self.assertEqual(w.project.counts(), (0, 3, 3))
        self.assertFalse(w.act_undo.isEnabled())

    def test_add_delete_geometry_all_undoable(self):
        w = self.window
        w.on_box_add_requested(300, 300, 40, 50)
        self.assertEqual(len(w.canvas._box_items), 3)
        new_id = w.project.photos[0].boxes[-1].id
        w.on_box_geometry_changed(new_id, 310, 320, 45, 55)
        self.assertEqual(w.project.photos[0].boxes[-1].x, 310)
        w.on_box_delete_requested(new_id)
        self.assertEqual(len(w.canvas._box_items), 2)
        for _ in range(3):
            w.undo_stack.undo()
        self.assertEqual([b.id for b in w.project.photos[0].boxes], ["b1", "b2"])
        self.assertEqual(len(w.canvas._box_items), 2)

    def test_drop_name_on_specific_box(self):
        w = self.window
        w.on_name_dropped("b2", "n3")
        self.assertEqual(w.project.photos[0].boxes[1].name_id, "n3")
        self.assertEqual(w._selected_box_id, "b2")
        self.assertEqual(self.project_json()["photos"][0]["boxes"][1]["name_id"], "n3")

    def test_temp_person_and_used_grey(self):
        w = self.window
        w.add_temp_person("临时同学")
        self.assertEqual(len(w.project.roster), 4)
        self.assertEqual(w.roster_panel.list_widget.count(), 4)
        w.on_box_clicked("b1")
        w.assign_name("n1")
        panel = w.roster_panel
        # 已用姓名置灰但仍可点选（定位到对应框；改绑走拖拽）
        self.assertTrue(panel.list_widget.item(0).flags()
                        & Qt.ItemFlag.ItemIsEnabled)
        self.assertEqual(panel.list_widget.item(0).foreground().color().name(),
                         "#a0a0a4")

    def test_switch_photo_uses_its_own_roster(self):
        """需求变更：每张照片一份单独名单，切照片不再共享。"""
        w = self.window
        w.on_box_clicked("b1")
        w.assign_name("n1")
        w.photo_list.setCurrentRow(1)
        self.assertEqual(w.roster_panel.list_widget.count(), 0)  # 第二张照片的独立空名单
        self.assertFalse(w.undo_stack.canUndo())  # 切照片清撤销栈
        # 名单只导入当前照片，不影响第一张照片
        w._merge_roster(parse_roster("李四"))
        self.assertEqual(w.roster_panel.list_widget.count(), 1)
        w.photo_list.setCurrentRow(0)
        self.assertEqual(w.roster_panel.list_widget.count(), 3)
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n1")
        self.assertEqual(w.project.photos[0].roster_ids, ["n1", "n2", "n3"])
        self.assertEqual(len(w.project.photos[1].roster_ids), 1)
        self.assertEqual(w.project.counts(), (1, 2, 3))
        self.assertEqual([item["name"] for item in self.project_json()["roster"]][:3],
                         ["张伟", "李娜", "王强"])

    def test_add_box_mode_toggle(self):
        w = self.window
        w.act_add_box.setChecked(True)
        self.assertEqual(w.canvas.mode(), "add")
        w.canvas.set_mode("select")
        w.act_add_box.setChecked(False)
        self.assertEqual(w.canvas.mode(), "select")

    def test_real_mouse_resize_and_drag(self):
        """真实鼠标：手柄改尺寸不动位置，拖框改位置不改尺寸。"""
        w = self.window
        w.resize(1400, 900)
        w.show()
        self.app.processEvents()
        c = w.canvas
        QTest.mouseClick(c.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier,
                         c.mapFromScene(c._box_items[0].rect().center()))
        self.app.processEvents()
        self.assertEqual(w._selected_box_id, "b1")

        item = c._box_items[0]
        hp = c.mapFromScene(item.mapToScene(item._handle.pos()))
        before = item.geometry()
        QTest.mousePress(c.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, hp)
        self.app.processEvents()
        QTest.mouseMove(c.viewport(), hp + QPoint(20, 15))
        self.app.processEvents()
        QTest.mouseRelease(c.viewport(), Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, hp + QPoint(20, 15))
        self.app.processEvents()
        resized = c._box_items[0].geometry()
        self.assertEqual(resized[:2], before[:2])
        self.assertNotEqual(resized[2:], before[2:])

        item = c._box_items[0]
        start = c.mapFromScene(item.rect().center())
        before = item.geometry()
        QTest.mousePress(c.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, start)
        self.app.processEvents()
        QTest.mouseMove(c.viewport(), start + QPoint(10, 6))
        self.app.processEvents()
        QTest.mouseRelease(c.viewport(), Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, start + QPoint(10, 6))
        self.app.processEvents()
        dragged = c._box_items[0].geometry()
        self.assertNotEqual(dragged[:2], before[:2])
        self.assertEqual(dragged[2:], before[2:])

    def test_redetect_preserves_names_and_is_undoable(self):
        """回归：重新检测曾静默清空已确认姓名且不可撤销。"""
        from unittest.mock import patch

        from app.core.project import Box

        w = self.window
        w.on_box_clicked("b1")
        w.assign_name("n1")
        self.assertEqual(w.project.counts(), (1, 2, 2))
        new_boxes = [Box("new1", 12, 12, 48, 48),
                     Box("new2", 82, 12, 48, 48),
                     Box("new3", 400, 300, 30, 30)]
        with patch.object(w, "_get_detector", return_value=object()), \
             patch("app.ui.main_window.detect_logged", return_value=new_boxes):
            w.redetect()
        self.assertEqual([b.id for b in w.project.photos[0].boxes],
                         ["new1", "new2", "new3"])
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n1")  # 姓名保留
        self.assertEqual(w.project.counts(), (1, 3, 2))  # 新检测结果多出一个框
        self.assertEqual(self.project_json()["photos"][0]["boxes"][0]["name_id"],
                         "n1")
        w.undo_stack.undo()
        self.assertEqual([b.id for b in w.project.photos[0].boxes],
                         ["b1", "b2"])
        self.assertEqual(w.project.photos[0].boxes[0].name_id, "n1")

    def test_real_mouse_add_box_mode(self):
        """补框模式下用图像内坐标拖出矩形，且模式保持不变以便连续补框。"""
        w = self.window
        w.resize(1400, 900)
        w.show()
        self.app.processEvents()
        c = w.canvas
        w.act_add_box.setChecked(True)
        self.app.processEvents()
        start = c.mapFromScene(QPointF(60, 60))
        end = c.mapFromScene(QPointF(140, 140))
        before = len(w.project.photos[0].boxes)
        QTest.mousePress(c.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, start)
        self.app.processEvents()
        QTest.mouseMove(c.viewport(), end)
        self.app.processEvents()
        QTest.mouseRelease(c.viewport(), Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, end)
        self.app.processEvents()
        self.assertEqual(len(w.project.photos[0].boxes), before + 1)
        self.assertEqual(c.mode(), "add")


if __name__ == "__main__":
    unittest.main()

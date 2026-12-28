"""界面姓名标签单测（offscreen，不导出、不联网）。

覆盖分支 4①②：已标注框下方带底色短标签、字号随框宽自适应、
错位避让不遮人脸、未标注留空、不显示编号与置信度。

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
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.roster import parse_roster
from app.ui.canvas import TAG_MAX_FONT, TAG_MIN_FONT
from app.ui.main_window import MainWindow


def make_image(path: Path, width: int = 640, height: int = 480) -> Path:
    img = np.full((height, width, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class NameTagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)  # 后加先执行：先释放日志句柄再删临时目录
        base = Path(self.tmp.name)
        img = make_image(base / "合影.jpg")
        self.root = base / "活动"
        project = Project.create(
            self.root, "活动", [str(img)],
            parse_roster("张伟\n李娜\n王强\n欧阳明月"))
        project.photos[0].boxes = [
            Box("b1", 20, 20, 80, 80, "n1"),
            Box("b2", 140, 20, 80, 80, "n2"),
            Box("b3", 260, 20, 40, 40, "n4"),   # 小框 + 长名，验字号自适应
            Box("b4", 20, 160, 80, 80, None),   # 未标注
            Box("b5", 140, 160, 80, 80, "n3"),
        ]
        project.save()
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.root))
        self.window.show()
        QApplication.processEvents()
        self.canvas = self.window.canvas

    def _item(self, box_id: str):
        return next(it for it in self.canvas._box_items
                    if it.box_id == box_id)

    def test_only_labeled_boxes_have_tags(self):
        tags = [it._tag for it in self.canvas._box_items]
        self.assertEqual(sum(tag is not None for tag in tags), 4)
        self.assertIsNone(self._item("b4")._tag)
        self.assertIsNone(self._item("b4").tag_rect())
        self.assertIsNone(self._item("b4").name)

    def test_tag_text_matches_roster_exactly(self):
        lookup = {it.box_id: it._tag.text()
                  for it in self.canvas._box_items if it._tag}
        self.assertEqual(lookup, {"b1": "张伟", "b2": "李娜",
                                  "b3": "欧阳明月", "b5": "王强"})
        # 不显示编号与置信度：标签文本就是姓名本身，无数字/百分号/冒号
        self.assertTrue(all(not any(ch.isdigit() or ch in "%:：" for ch in text)
                            for text in lookup.values()))

    def test_font_size_adapts_to_box_width(self):
        sizes = {it.box_id: it._tag.font_size()
                 for it in self.canvas._box_items if it._tag}
        self.assertLess(sizes["b3"], sizes["b1"])  # 40 宽小框字号小于 80 宽
        self.assertEqual(sizes["b1"], TAG_MAX_FONT)  # 80*0.9/2=36 → 上限
        self.assertEqual(sizes["b3"], TAG_MIN_FONT)  # 40*0.9/4=9 → 下限
        self.assertTrue(all(TAG_MIN_FONT <= size <= TAG_MAX_FONT
                            for size in sizes.values()))

    def test_tags_do_not_overlap_or_cover_faces(self):
        faces = [it.rect() for it in self.canvas._box_items]
        tags = [it.tag_rect() for it in self.canvas._box_items
                if it.tag_rect() is not None]
        for i, first in enumerate(tags):
            for second in tags[i + 1:]:
                self.assertFalse(first.intersects(second))
            for face in faces:
                self.assertFalse(first.intersects(face))

    def test_clicking_tag_does_not_pan_or_change_selection(self):
        self.canvas.set_selected("b1")
        self.window.on_box_clicked("b1")
        tag = self._item("b1")._tag
        point = self.canvas.mapFromScene(tag.sceneBoundingRect().center())
        QTest.mouseClick(self.canvas.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)
        QApplication.processEvents()
        self.assertEqual(self.window._selected_box_id, "b1")
        self.assertFalse(self.canvas._panning)

    def test_assign_and_clear_refresh_tags(self):
        self.window.on_box_clicked("b1")
        # 已用姓名单击只定位、不改绑；改绑走拖拽（一一对应需求）
        self.window.assign_name("n3")
        QApplication.processEvents()
        self.assertEqual(self._item("b1")._tag.text(), "张伟")
        self.assertEqual(self.window._selected_box_id, "b5")
        self.window.on_name_dropped("b1", "n3")  # 拖拽改绑到「王强」
        QApplication.processEvents()
        self.assertEqual(self._item("b1")._tag.text(), "王强")
        self.assertIsNone(self._item("b5")._tag)  # 一个姓名只贴一个框
        self.window.clear_association()
        QApplication.processEvents()
        self.assertIsNone(self._item("b1")._tag)
        self.assertEqual(self.window.project.counts(), (2, 3, 2))

    def test_resize_updates_tag_font_size(self):
        item = self._item("b1")
        self.assertEqual(item._tag.font_size(), TAG_MAX_FONT)
        item.resize_from_handle(
            QPointF(item.rect().x() + 30, item.rect().y() + 80))
        self.assertLess(item._tag.font_size(), TAG_MAX_FONT)
        self.assertGreaterEqual(item._tag.font_size(), TAG_MIN_FONT)


if __name__ == "__main__":
    unittest.main()

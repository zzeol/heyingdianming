"""姓名标签「就近贴本人」回归测试。

复现真实缺陷：84 人坝上小学合影里，周士钱框正下方紧贴着旁边一列的人脸框，
旧规则把"不遮人脸"当硬约束，标签被逐行下推到 110 场景单位外的空隙，
姓名与本人完全脱节（用户反馈「姓名放不到他的位置」）。

覆盖：就近优先打分、标签间仍不重叠、界面引导线、导出图布局一致。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from app.core.layout import (
    conflict_count, plan_tag_layout, tag_overlap_count,
)
from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.render import build_tags, layout_tags, render_annotated_image
from app.core.roster import parse_roster
from app.ui.canvas import Canvas


def make_image(path: Path, width: int = 640, height: int = 480) -> Path:
    img = np.full((height, width, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


# 目标框与干扰框：目标框下方 2px 起就是标签，右侧紧挨着另一张脸
TARGET_FACE = (100.0, 100.0, 50.0, 60.0)
NEIGHBOR_FACE = (150.0, 166.0, 54.0, 66.0)   # 与标签原位右侧相交
TAG = (90.0, 162.0, 70.0, 34.0)              # 框下方居中
BOUNDS = (0.0, 0.0, 640.0, 480.0)
FACES = [TARGET_FACE, NEIGHBOR_FACE]
ITEMS = [(TAG, TARGET_FACE)]


class PlanTagLayoutTests(unittest.TestCase):
    def test_default_mode_still_strictly_avoids_faces(self):
        """默认模式保留原始约定：宁可错位也不压任何人脸框。"""
        placed = plan_tag_layout(ITEMS, FACES, BOUNDS)
        self.assertEqual(conflict_count(placed, FACES), 0)
        self.assertEqual(tag_overlap_count(placed), 0)

    def test_prefer_near_keeps_tag_beside_its_own_face(self):
        placed = plan_tag_layout(ITEMS, FACES, BOUNDS, prefer_near=True)
        x, y, w, h = placed[0]
        self.assertLessEqual(y - (TARGET_FACE[1] + TARGET_FACE[3]), 6)
        self.assertLess(abs((x + w / 2) - (TARGET_FACE[0] + TARGET_FACE[2] / 2)), 30)
        self.assertEqual(tag_overlap_count(placed), 0)
        self.assertTrue(0 <= x and x + w <= BOUNDS[2]
                        and 0 <= y and y + h <= BOUNDS[3])

    def test_dense_grid_never_loses_proximity_or_overlaps_tags(self):
        """6×4 密集网格全部标注：每个标签离自己框不超过两行。"""
        faces = [(col * 70, row * 70, 50, 58) for row in range(4)
                 for col in range(6)]
        bounds = (0, 0, 420, 420)
        items = [((f[0] - 8, f[1] + f[3] + 2, 66, 30), f) for f in faces]
        placed = plan_tag_layout(items, faces, bounds, prefer_near=True)
        self.assertEqual(len(placed), len(items))
        self.assertEqual(tag_overlap_count(placed), 0)
        for (x, y, w, h), face in zip(placed, faces):
            self.assertLess(abs(y - (face[1] + face[3])), 3 * (h + 2))
            self.assertGreaterEqual(x, bounds[0])
            self.assertLessEqual(x + w, bounds[2])

    def test_tag_overlap_count_ignores_face_overlap(self):
        tags = [(0, 0, 10, 10), (5, 5, 10, 10)]
        self.assertEqual(tag_overlap_count(tags), 1)
        self.assertEqual(tag_overlap_count([tags[0]]), 0)


class CanvasTagPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.image = make_image(Path(self.tmp.name) / "合影.jpg")

    def test_dense_face_gets_near_tag_with_leader_line(self):
        canvas = Canvas()
        canvas.resize(600, 400)
        self.assertTrue(canvas.load_image(str(self.image)))
        canvas.set_boxes([
            {"id": "b1", "x": 100, "y": 100, "w": 50, "h": 60,
             "name_id": "n1"},
            {"id": "b2", "x": 150, "y": 166, "w": 54, "h": 66,
             "name_id": None},
            {"id": "b3", "x": 300, "y": 100, "w": 50, "h": 60,
             "name_id": "n2"},
        ], names={"n1": "周士钱", "n2": "张伟"})
        target = next(it for it in canvas._box_items if it.box_id == "b1")
        tag = target.tag_rect()
        self.assertIsNotNone(tag)
        self.assertLessEqual(tag.y() - target.rect().bottom(), 6)
        # 小错位也画引导线，静态看得出姓名属于哪个框
        self.assertTrue(target._tag.has_leader())
        from PySide6.QtCore import QRectF
        self.assertTrue(target._tag.boundingRect().contains(
            QRectF(0, 0, tag.width(), tag.height())))
        tags = [(t.x(), t.y(), t.width(), t.height())
                for it in canvas._box_items if (t := it.tag_rect())]
        self.assertEqual(tag_overlap_count(tags), 0)

    def test_tag_still_follows_box_when_dragged(self):
        """标签是框子项，拖动后相对位置不变、引导线仍在。"""
        canvas = Canvas()
        canvas.load_image(str(self.image))
        canvas.set_boxes([
            {"id": "b1", "x": 100, "y": 100, "w": 50, "h": 60,
             "name_id": "n1"},
            {"id": "b2", "x": 150, "y": 166, "w": 54, "h": 66,
             "name_id": None},
        ], names={"n1": "周士钱"})
        item = canvas._box_items[0]
        before = item.tag_rect()
        item.setPos(30, 40)
        self.assertEqual(item.tag_rect(), before)
        self.assertTrue(item._tag.has_leader())


class ExportTagPlacementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        base = Path(self.tmp.name)
        image = make_image(base / "合影.jpg")
        self.root = base / "活动"
        self.project = Project.create(
            self.root, "活动", [str(image)], parse_roster("周士钱\n张伟"))
        self.project.photos[0].boxes = [
            Box("b1", 100, 100, 50, 60, "n1"),
            Box("b2", 150, 166, 54, 66, None),
        ]
        self.project.save()

    def test_layout_tags_stays_near_and_unique(self):
        photo = self.project.photos[0]
        faces = [(b.x, b.y, b.w, b.h) for b in photo.boxes]
        specs = build_tags(photo, {p.id: p.name for p in self.project.roster})
        placed = layout_tags(specs, faces, (0, 0, 640, 480))
        self.assertEqual(len(placed), 1)
        self.assertLessEqual(placed[0][1] - 160, 6)
        self.assertEqual(tag_overlap_count(placed), 0)

    def test_render_draws_leader_line_between_face_and_tag(self):
        out = render_annotated_image(self.project, self.project.photos[0])
        from PIL import Image
        with Image.open(out) as img:
            # 引导线是深色描边 + 白芯；深色像素只可能来自引导线
            # （原图 (210,180,150)、蓝标签 (47,111,237)、橙框、白字都不满足）
            dark = sum(1 for r, g, b in img.getdata()
                       if r < 120 and g < 130 and b < 150)
        self.assertGreaterEqual(dark, 3,
                                "错位标签缺少引导线，导出图上仍看不出姓名归属")


if __name__ == "__main__":
    unittest.main()

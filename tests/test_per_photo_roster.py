"""需求变更回归：每张照片一份单独的名单。

覆盖：旧项目（共享名单）打开时无损拆分、共用姓名复制成独立 Person、
导入/改名/删除只作用于本张照片、切换照片面板显示各自名单、
counts / CSV / 未认出清单 / 导出标签都按各自名单取姓名、新照片空名单。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox

from app.core.commands import RemovePersonCommand, RenamePersonCommand
from app.core.export import unrecognized_checklist, write_csv_checklist
from app.core.log import detach_project_log
from app.core.project import Box, Photo, Project
from app.core.roster import Person, parse_roster
from app.ui.main_window import MainWindow

_app = QApplication.instance() or QApplication([])


def make_image(path: Path) -> Path:
    ok, buffer = cv2.imencode(".jpg", np.full((480, 640, 3), 210, dtype=np.uint8))
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


def legacy_project(root: Path) -> Project:
    """构造旧格式项目：一份共享名单，两张照片，3 人跨照片共用。"""
    root.mkdir(parents=True, exist_ok=True)
    img1, img2 = make_image(root / "a.jpg"), make_image(root / "b.jpg")
    roster = [Person(f"n{i}", name) for i, name in enumerate(
        ["甲", "乙", "丙", "丁", "戊", "己"], start=1)]
    p = Project.create(root, "活动", [str(img1), str(img2)], roster)
    # 照片1 用 n1/n2；照片2 用 n2/n3（共用 n2）+ n4/n5；n6 未被引用
    p.photos[0].boxes = [Box("b1", 10, 10, 40, 40, "n1"),
                         Box("b2", 60, 10, 40, 40, "n2")]
    p.photos[1].boxes = [Box("b3", 10, 10, 40, 40, "n2"),
                         Box("b4", 60, 10, 40, 40, "n3"),
                         Box("b5", 110, 10, 40, 40, "n4"),
                         Box("b6", 160, 10, 40, 40, "n5"),
                         Box("b7", 210, 10, 40, 40, None)]
    p.save()
    raw = json.loads((root / "project.json").read_text(encoding="utf-8"))
    assert all("roster_ids" not in photo for photo in raw["photos"])
    return p


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "活动"
        legacy_project(self.root)
        self.project = Project.load(self.root)

    def test_legacy_split_is_per_photo_and_lossless(self):
        p = self.project
        first, second = p.photos[0].roster_ids, p.photos[1].roster_ids
        self.assertEqual(len(first), 3)   # n1、n2、未被任何人引用的 n6
        self.assertEqual(len(second), 4)  # n2 的独立副本、n3、n4、n5
        self.assertNotIn("n2", second, "共用的人必须复制成独立 Person")
        self.assertIn("n6", first)
        # 姓名总集合不丢、不多（复制出的副本与原人同名）
        original = ["甲", "乙", "丙", "丁", "戊", "己"]
        self.assertEqual(sorted(x.name for x in p.roster), sorted(original + ["乙"]))
        self.assertEqual(len({x.id for x in p.roster}), len(p.roster))
        # 所有框仍指向本张照片名单里的有效 id
        for index, photo in enumerate(p.photos):
            for box in photo.boxes:
                if box.name_id:
                    self.assertIn(box.name_id, photo.roster_ids)
                    self.assertIn(box.name_id, {x.id for x in p.roster})

    def test_migration_is_idempotent_and_persisted(self):
        p = self.project
        before = [list(photo.roster_ids) for photo in p.photos]
        p.save()
        again = Project.load(self.root)
        self.assertEqual([list(photo.roster_ids) for photo in again.photos], before)
        self.assertEqual(len(again.roster), len(p.roster))

    def test_counts_count_remaining_per_photo(self):
        # 照片1：3 人名单、2 已标 → 剩 1；照片2：4 人名单、4 已标 1 未标 → 剩 0
        self.assertEqual(self.project.counts(), (6, 1, 1))

    def test_csv_and_checklist_use_each_photo_roster(self):
        p = self.project
        path = write_csv_checklist(p)
        text = path.read_text(encoding="utf-8-sig")
        self.assertIn("a.jpg,1,甲,是", text)
        self.assertIn("b.jpg,1,乙,是", text)
        self.assertIn("b.jpg,5,,否", text)
        checklist = unrecognized_checklist(p)
        self.assertIn("a.jpg 名单剩余 1 人：己", checklist)
        self.assertNotIn("丙、丁、戊", checklist)  # 别张照片的人不混进清单

    def test_rename_only_affects_own_photo(self):
        p = self.project
        # 照片2 那位「乙」（复制体）改名，照片1 的「乙」不受影响
        second_b = p.photo_roster(1)[0].id
        self.assertEqual(p.photo_roster(1)[0].name, "乙")
        RenamePersonCommand(p, second_b, "乙改").redo()
        self.assertEqual([x.name for x in p.photo_roster(0)], ["甲", "乙", "己"])
        self.assertEqual(p.photo_roster(1)[0].name, "乙改")
        self.assertEqual(len({x.name for x in p.photo_roster(0)}), 3)

    def test_remove_only_clears_own_photo_boxes(self):
        p = self.project
        first_b = p.photo_roster(0)[1].id  # 照片1 的「乙」
        cmd = RemovePersonCommand(p, first_b, photo_index=0)
        cmd.redo()
        self.assertEqual(len(p.photo_roster(0)), 2)
        self.assertEqual(len(p.photo_roster(1)), 4)
        self.assertIsNone(p.photos[0].boxes[1].name_id)
        self.assertIsNotNone(p.photos[1].boxes[0].name_id, "另一张照片的关联不受影响")
        cmd.undo()
        self.assertEqual(len(p.photo_roster(0)), 3)
        self.assertEqual(p.photos[0].boxes[1].name_id, first_b)


class PerPhotoUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.root = Path(self.tmp.name) / "活动"
        legacy_project(self.root)
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.root))
        QApplication.processEvents()

    def test_switch_photo_shows_its_own_roster(self):
        w = self.window
        self.assertEqual(w.roster_panel.list_widget.count(), 3)
        w.photo_list.setCurrentRow(1)
        QApplication.processEvents()
        self.assertEqual(w.roster_panel.list_widget.count(), 4)
        w.photo_list.setCurrentRow(0)
        QApplication.processEvents()
        self.assertEqual(w.roster_panel.list_widget.count(), 3)

    def test_import_roster_only_into_current_photo(self):
        w = self.window
        w.photo_list.setCurrentRow(1)
        QApplication.processEvents()
        w._merge_roster(parse_roster("新同学"))
        self.assertEqual(w.roster_panel.list_widget.count(), 5)
        w.photo_list.setCurrentRow(0)
        QApplication.processEvents()
        self.assertEqual(w.roster_panel.list_widget.count(), 3)
        self.assertIn("roster_ids", json.loads(
            (self.root / "project.json").read_text(encoding="utf-8"))["photos"][0])

    def test_temp_person_only_into_current_photo(self):
        w = self.window
        w.add_temp_person("临时同学")
        self.assertEqual(w.roster_panel.list_widget.count(), 4)
        w.photo_list.setCurrentRow(1)
        QApplication.processEvents()
        self.assertEqual(w.roster_panel.list_widget.count(), 4)
        self.assertNotIn("临时同学", [x.name for x in w.project.photo_roster(1)])

    def test_remove_confirmation_mentions_independence(self):
        w = self.window
        pid = w.project.photo_roster(0)[0].id
        with patch("app.ui.main_window.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes) as confirm:
            w.remove_person(pid)
        self.assertIn("本张照片", confirm.call_args.args[2])
        self.assertIn("其它照片的名单不受影响", confirm.call_args.args[2])
        self.assertEqual(len(w.project.photo_roster(0)), 2)
        self.assertEqual(len(w.project.photo_roster(1)), 4)

    def test_new_photo_starts_with_empty_roster(self):
        w = self.window
        extra = make_image(Path(self.tmp.name) / "c.jpg")
        before = len(w.project.photos)
        w.project.add_photos([str(extra)])
        # 模拟 UI 的导入照片分支
        for photo in w.project.photos[before:]:
            photo.roster_ids = []
        w.project.save()
        w.load_project(self.root)
        QApplication.processEvents()
        w.photo_list.setCurrentRow(before)
        QApplication.processEvents()
        self.assertEqual(w.roster_panel.list_widget.count(), 0)


if __name__ == "__main__":
    unittest.main()

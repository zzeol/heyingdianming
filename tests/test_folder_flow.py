"""一步流程测试：选文件夹即新建/续标，不再弹「活动名称」与「选照片」框。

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

from app.core.log import detach_project_log
from app.core.project import (PROJECT_OWNED, Project, clear_project,
                              delete_project)
from app.core.render import EXPORT_DIR_NAME
from app.ui.main_window import MainWindow


def make_image(path: Path, width: int = 320, height: int = 240) -> Path:
    img = np.full((height, width, 3), 205, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class FolderFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.base = Path(self.tmp.name)
        self.window = MainWindow()
        self.addCleanup(self.window.close)

    def make_folder(self, name: str = "合影集") -> Path:
        root = self.base / name
        root.mkdir()
        return root

    def choose(self, root: Path, **kwargs):
        """点「选择文件夹」，同时监视不该再出现的两个输入框。"""
        with patch("app.ui.main_window.QFileDialog.getExistingDirectory",
                   return_value=str(root)) as dlg, \
             patch("app.ui.main_window.QInputDialog.getText") as text_dlg, \
             patch("app.ui.main_window.QFileDialog.getOpenFileNames") as file_dlg, \
             patch("app.ui.main_window.QMessageBox.warning") as warn:
            result = self.window.choose_folder()
            return result, dlg, text_dlg, file_dlg, warn

    # ---------- 就地新建 ----------

    def test_folder_with_photos_creates_in_place_without_prompts(self):
        root = self.make_folder()
        for n in ("C.jpg", "A.jpg", "B.jpg"):
            make_image(root / n)
        (root / "说明.txt").write_text("用户自己的文件", encoding="utf-8")
        sub = root / "导出结果"
        sub.mkdir()
        make_image(sub / "上次导出.jpg")

        self.choose(root)
        p = self.window.project
        self.assertIsNotNone(p)
        self.assertEqual(p.root, root)
        self.assertEqual(p.activity_name, "合影集")          # 活动名 = 文件夹名
        self.assertEqual(len(p.photos), 3)
        self.assertEqual([Path(x.file).name for x in p.photos],
                         ["A.jpg", "B.jpg", "C.jpg"])       # 文件名排序稳定
        self.assertTrue((root / "project.json").is_file())
        self.assertTrue((root / "logs").is_dir())
        self.assertEqual(len(list((root / "photos").glob("*.jpg"))), 3)
        # 用户原有文件一律保留，子目录不被扫描
        self.assertTrue((root / "C.jpg").is_file())
        self.assertEqual((root / "说明.txt").read_text(encoding="utf-8"),
                         "用户自己的文件")
        self.assertTrue((sub / "上次导出.jpg").is_file())
        self.assertEqual(json.loads((root / "project.json").read_text(
            encoding="utf-8"))["activity_name"], "合影集")
        self.assertIn("3 张合影", self.window.statusBar().currentMessage())

    def test_no_activity_name_or_photo_picker_dialogs(self):
        root = self.make_folder()
        make_image(root / "合影.jpg")
        _, dlg, text_dlg, file_dlg, warn = self.choose(root)
        dlg.assert_called_once()
        self.assertEqual(dlg.call_args.args[1], "选择合影文件夹")
        text_dlg.assert_not_called()      # 截图里那个「活动名称」框不再出现
        file_dlg.assert_not_called()      # 也不再弹一次文件多选
        warn.assert_not_called()

    def test_empty_folder_then_import_more_photos(self):
        root = self.make_folder("空活动")
        self.choose(root)
        self.assertEqual(self.window.project.activity_name, "空活动")
        # 空文件夹选择时自动写入内置示例（小学毕业照 + 37 人预标注）
        self.assertEqual(len(self.window.project.photos), 1)
        self.assertEqual(len(self.window.project.roster), 37)
        self.assertTrue((root / "project.json").is_file())

        img1 = make_image(self.base / "外借1.jpg")
        img2 = make_image(self.base / "外借2.jpg")
        with patch("app.ui.main_window.QFileDialog.getOpenFileNames",
                   return_value=([str(img1), str(img2)], "")):
            self.window.import_photos()
        self.assertEqual(len(self.window.project.photos), 3)
        # 每张照片一份单独名单，新导入的照片从空名单开始
        self.assertEqual([x.roster_ids for x in self.window.project.photos[1:]],
                         [[], []])

    def test_top_level_only_and_reserved_dir_guard(self):
        root = self.make_folder()
        make_image(root / "顶层.jpg")
        photos = root / "photos"
        photos.mkdir()
        make_image(photos / "已有文件.jpg")
        _, _, _, _, warn = self.choose(root)
        self.assertIsNone(self.window.project)
        self.assertFalse((root / "project.json").exists())
        self.assertTrue((photos / "已有文件.jpg").is_file())
        warn.assert_called_once()
        self.assertIn("photos/", warn.call_args.args[2])

    def test_open_or_create_created_flag(self):
        root = self.make_folder()
        make_image(root / "a.jpg")
        project, created = Project.open_or_create(root)
        self.assertTrue(created)
        self.assertEqual(project.activity_name, root.name)
        project2, created2 = Project.open_or_create(root)
        self.assertFalse(created2)
        self.assertEqual(len(project2.photos), 1)

    # ---------- 续标 ----------

    def test_existing_project_continues_not_reimported(self):
        root = self.make_folder("续标活动")
        img = make_image(self.base / "来源.jpg")
        p = Project.create(root, "2026 年会", [str(img)])
        from app.core.project import Box
        p.photos[0].boxes = [Box("b1", 1, 2, 30, 30)]
        p.save()

        self.assertTrue(self.window.open_folder(root))
        self.assertEqual(self.window.project.activity_name, "2026 年会")
        self.assertEqual(len(self.window.project.photos), 1)
        self.assertEqual([b.id for b in self.window.project.photos[0].boxes],
                         ["b1"])
        self.assertEqual(len(list((root / "photos").glob("*.jpg"))), 1)

    def test_switch_folder_releases_log_handle(self):
        a, b = self.make_folder("甲"), self.make_folder("乙")
        make_image(a / "a.jpg")
        make_image(b / "b.jpg")
        self.assertTrue(self.window.open_folder(a))
        self.assertTrue((a / "logs" / "app.log").is_file())
        self.assertTrue(self.window.open_folder(b))   # 不出现 WinError 32
        self.assertEqual(self.window.project.root, b)
        self.assertTrue((b / "logs" / "app.log").is_file())
        self.assertTrue((a / "logs" / "app.log").is_file())

    # ---------- 清除标注数据（就地项目的安全底线） ----------

    def test_clear_keeps_user_files_removes_only_owned(self):
        root = self.make_folder()
        original = make_image(root / "原图.jpg")
        (root / "我的笔记.txt").write_text("保留", encoding="utf-8")
        self.choose(root)
        export = root / EXPORT_DIR_NAME
        export.mkdir(exist_ok=True)
        (export / "标注图.jpg").write_bytes(b"fake")
        self.assertEqual(set(PROJECT_OWNED) & {EXPORT_DIR_NAME}, {EXPORT_DIR_NAME})

        with patch("app.ui.main_window.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes):
            self.window.clear_project_data()
        self.assertIsNone(self.window.project)
        for name in PROJECT_OWNED:
            self.assertFalse((root / name).exists(), f"应被清除：{name}")
        self.assertTrue(original.is_file())
        self.assertEqual((root / "我的笔记.txt").read_text(encoding="utf-8"),
                         "保留")

    def test_clear_cancel_keeps_everything(self):
        root = self.make_folder()
        make_image(root / "原图.jpg")
        self.choose(root)
        with patch("app.ui.main_window.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.No):
            self.window.clear_project_data()
        self.assertIsNotNone(self.window.project)
        self.assertTrue((root / "project.json").is_file())
        self.assertTrue((root / "photos").is_dir())

    def test_clear_guard_on_non_project(self):
        with self.assertRaises(ValueError):
            clear_project(self.base)
        with self.assertRaises(ValueError):
            delete_project(self.base)

    def test_ui_exposes_one_folder_action(self):
        texts = [a.text() for a in self.window.findChildren(type(
            self.window.act_folder))]
        self.assertIn("选择文件夹", texts)
        self.assertIn("清除标注数据", texts)
        for old in ("新建项目", "打开项目（续标）", "删除项目"):
            self.assertNotIn(old, texts)
        self.assertEqual(PROJECT_OWNED[0], "project.json")

    def test_startup_argument_uses_folder_flow(self):
        main_py = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(
            encoding="utf-8")
        self.assertIn("window.open_folder(project_arg)", main_py)
        self.assertNotIn("window.load_project(project_arg)", main_py)


if __name__ == "__main__":
    unittest.main()

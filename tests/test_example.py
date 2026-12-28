"""内置示例（小学毕业照 + 37 人预标注）测试。

覆盖：资源完整性、名单与 37 框一一对应、空文件夹自动写入、
已有照片/项目目录绝不写入、启动默认示例、示例工作目录幂等重建。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtWidgets import QApplication

from app.core import example as example_mod
from app.core.example import (
    EXAMPLE_IMAGE_NAME, apply_example_to_matching_photos, ensure_example_project,
    example_asset_dir, example_data, is_example_image, is_seedable_folder,
    seed_example,
)
from app.core.log import detach_project_log
from app.core.project import PROJECT_FILE, Project
from app.ui.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[1]


def make_image(path: Path) -> None:
    img = np.full((80, 120, 3), 200, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buf.tobytes())


class ExampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.orig_localappdata = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = self.tmp.name
        self.addCleanup(self._restore_localappdata)

    def _restore_localappdata(self):
        if self.orig_localappdata is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self.orig_localappdata

    def test_bundled_example_assets_complete_and_consistent(self):
        data, image = example_data()
        self.assertEqual(EXAMPLE_IMAGE_NAME, "示例_小学毕业照.png")
        self.assertEqual((example_asset_dir() / EXAMPLE_IMAGE_NAME).name,
                         EXAMPLE_IMAGE_NAME)
        self.assertFalse((example_asset_dir() / "小学毕业照.png").exists(),
                         "内置示例不应保留旧文件名")
        img = cv2.imdecode(np.frombuffer(image, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual((img.shape[1], img.shape[0]), (1773, 1330))
        roster = data["roster"]
        photo = data["photos"][0]
        boxes = photo["boxes"]
        self.assertEqual(photo["file"], f"photos/{EXAMPLE_IMAGE_NAME}")
        self.assertEqual(len(roster), 37)
        self.assertEqual(len(boxes), 37)
        self.assertEqual(len(photo["roster_ids"]), 37)
        ids = [p["id"] for p in roster]
        self.assertEqual(set(photo["roster_ids"]), set(ids))
        self.assertEqual(len({b["name_id"] for b in boxes}), 37)
        self.assertTrue(all(b["name_id"] in ids for b in boxes))
        names = [p["name"] for p in roster]
        self.assertEqual(len({n for n in names}), 37)
        self.assertEqual(names.count("老师01"), 1)
        self.assertEqual(names.count("老师02"), 1)
        self.assertEqual(names.count("老师03"), 1)
        # 三位老师对应前排中间三个框
        lookup = {p["id"]: p["name"] for p in roster}
        teacher_x = sorted(b["x"] for b in boxes
                           if lookup[b["name_id"]].startswith("老师"))
        self.assertEqual(teacher_x, [722, 861, 985])

    def test_seed_only_when_no_photos_or_project(self):
        base = Path(self.tmp.name)
        empty = base / "空文件夹"
        empty.mkdir()
        (empty / "说明.txt").write_text("保留我", encoding="utf-8")
        self.assertTrue(is_seedable_folder(empty))
        project = seed_example(empty)
        self.assertIsNotNone(project)
        self.assertEqual(len(project.roster), 37)
        self.assertEqual(len(project.photos[0].boxes), 37)
        self.assertTrue((empty / PROJECT_FILE).is_file())
        self.assertTrue((empty / "photos" / EXAMPLE_IMAGE_NAME).is_file())
        self.assertEqual((empty / "说明.txt").read_text(encoding="utf-8"), "保留我")
        self.assertFalse(is_seedable_folder(empty))
        self.assertIsNone(seed_example(empty))

        with_photo = base / "我的合影"
        with_photo.mkdir()
        make_image(with_photo / "IMG_001.jpg")
        self.assertFalse(is_seedable_folder(with_photo))
        self.assertIsNone(seed_example(with_photo))
        self.assertEqual(len(list(with_photo.iterdir())), 1,
                         "已有照片的文件夹绝不能被写入示例")

    def test_main_window_opens_example_on_start(self):
        window = MainWindow()
        self.addCleanup(window.close)
        self.assertTrue(window.open_example())
        self.assertIsNotNone(window.project)
        self.assertEqual(len(window.project.roster), 37)
        self.assertEqual(len(window.canvas._box_items), 37)
        self.assertTrue(all(it._tag is not None for it in window.canvas._box_items))
        self.assertIn("示例", window.statusBar().currentMessage())

    def test_open_folder_auto_seeds_empty_folder(self):
        window = MainWindow()
        self.addCleanup(window.close)
        empty = Path(self.tmp.name) / "新建活动"
        empty.mkdir()
        self.assertTrue(window.open_folder(empty))
        self.assertEqual(window.project.root, empty)
        self.assertEqual(window.project.activity_name, "新建活动")
        self.assertEqual(len(window.project.roster), 37)
        self.assertEqual(len(Project.load(empty).photos[0].boxes), 37)
        self.assertIn("示例", window.statusBar().currentMessage())

        # 对已有用户照片的文件夹仍走原一步流程，不写示例
        own = Path(self.tmp.name) / "用户合影"
        own.mkdir()
        make_image(own / "IMG_100.jpg")
        self.assertTrue(window.open_folder(own))
        self.assertEqual(len(window.project.roster), 0)
        self.assertEqual(len(window.project.photos), 1)
        self.assertFalse((own / "photos" / EXAMPLE_IMAGE_NAME).exists())

    def test_is_example_image_by_content(self):
        master = example_asset_dir() / EXAMPLE_IMAGE_NAME
        self.assertTrue(is_example_image(master))
        fake = Path(self.tmp.name) / EXAMPLE_IMAGE_NAME
        make_image(fake)
        self.assertFalse(is_example_image(fake), "同名不同内容不能误判为示例")
        shutil.copy2(master, fake)
        self.assertTrue(is_example_image(fake), "内容一致即应识别，不依赖文件名或路径")

    def test_open_folder_with_example_photo_auto_applies_annotations(self):
        window = MainWindow()
        self.addCleanup(window.close)
        folder = Path(self.tmp.name) / "含毕业照的文件夹"
        folder.mkdir()
        shutil.copy2(example_asset_dir() / EXAMPLE_IMAGE_NAME,
                     folder / "小学毕业照.png")
        make_image(folder / "IMG_001.jpg")

        self.assertTrue(window.open_folder(folder))
        project = window.project
        self.assertEqual(project.root, folder)
        self.assertEqual(project.activity_name, "含毕业照的文件夹")
        self.assertEqual(len(project.photos), 2)
        # 示例照片按内容识别并套用 37 人，另一张普通照片保持独立空名单
        example_index = next(i for i, p in enumerate(project.photos)
                             if p.file.endswith("小学毕业照.png"))
        self.assertEqual(len(project.photos[example_index].boxes), 37)
        self.assertEqual(len(project.photo_roster(example_index)), 37)
        names = [p.name for p in project.photo_roster(example_index)]
        self.assertIn("学生01", names)
        self.assertIn("老师01", names)
        self.assertEqual(len({p.id for p in project.roster}), 37)
        other_index = 1 - example_index
        self.assertEqual(project.photos[other_index].roster_ids, [])
        self.assertIn("小学毕业照", window.statusBar().currentMessage())
        # 原图保留在顶层，软件副本只有两张，未额外写入示例副本
        self.assertTrue((folder / "小学毕业照.png").is_file())
        self.assertEqual(len(list((folder / "photos").iterdir())), 2)
        # 落盘后可续标还原
        reloaded = Project.load(folder)
        self.assertEqual(len(reloaded.photos[example_index].boxes), 37)
        self.assertEqual(len(reloaded.photo_roster(example_index)), 37)

    def test_existing_annotations_are_never_overwritten(self):
        window = MainWindow()
        self.addCleanup(window.close)
        folder = Path(self.tmp.name) / "已标注活动"
        folder.mkdir()
        shutil.copy2(example_asset_dir() / EXAMPLE_IMAGE_NAME,
                     folder / "小学毕业照.png")
        self.assertTrue(window.open_folder(folder))
        project = window.project
        # 用户改了第一个姓名，再打开同一文件夹续标，不应被示例覆盖
        first = project.photo_roster(0)[0]
        project.set_person_name(first.id, "我改过的名字")
        project.save()
        window.close()

        window2 = MainWindow()
        self.addCleanup(window2.close)
        self.assertTrue(window2.open_folder(folder))
        self.assertIn("我改过的名字", [p.name for p in window2.project.photo_roster(0)])
        self.assertEqual(len(window2.project.photo_roster(0)), 37)
        self.assertEqual(apply_example_to_matching_photos(window2.project), 0)

    def test_import_example_photo_auto_applies(self):
        window = MainWindow()
        self.addCleanup(window.close)
        folder = Path(self.tmp.name) / "导入活动"
        folder.mkdir()
        self.assertTrue(window.open_folder(folder))
        self.assertEqual(len(window.project.roster), 37, "空文件夹仍写入示例")
        # 再建一个普通项目，通过「导入照片」加入示例毕业照
        other = Path(self.tmp.name) / "普通活动"
        other.mkdir()
        make_image(other / "IMG_001.jpg")
        self.assertTrue(window.open_folder(other))
        source = Path(self.tmp.name) / "待导入的毕业照.png"
        shutil.copy2(example_asset_dir() / EXAMPLE_IMAGE_NAME, source)
        with patch("app.ui.main_window.QFileDialog.getOpenFileNames",
                   return_value=([str(source)], "")):
            window.import_photos()
        self.assertEqual(len(window.project.photos), 2)
        self.assertEqual(len(window.project.photos[1].boxes), 37)
        self.assertEqual(len(window.project.photo_roster(1)), 37)
        self.assertEqual(window.project.photos[0].roster_ids, [])

    def test_ensure_example_project_migrates_legacy_filename(self):
        home = example_mod.example_home()
        (home / "photos").mkdir(parents=True, exist_ok=True)
        data, image = example_data()
        legacy = home / "photos" / "小学毕业照.png"
        legacy.write_bytes(image)
        old_data = json.loads(json.dumps(data))
        old_data["photos"][0]["file"] = "photos/小学毕业照.png"
        (home / PROJECT_FILE).write_text(
            json.dumps(old_data, ensure_ascii=False), encoding="utf-8")

        project = ensure_example_project()
        self.assertEqual(project.photos[0].file, f"photos/{EXAMPLE_IMAGE_NAME}")
        self.assertTrue((home / "photos" / EXAMPLE_IMAGE_NAME).is_file())
        self.assertFalse(legacy.exists(), "旧文件名副本应被迁移清理")
        self.assertEqual(len(project.roster), 37)

    def test_ensure_example_project_is_idempotent_and_recovers(self):
        first = ensure_example_project()
        home = example_mod.example_home()
        project_file = home / PROJECT_FILE
        image_file = home / "photos" / EXAMPLE_IMAGE_NAME
        original = project_file.read_bytes()
        second = ensure_example_project()
        self.assertEqual(first.roster[0].name, second.roster[0].name)
        self.assertEqual(project_file.read_bytes(), original)
        # 图片损坏时自动用内置资源重建
        image_file.write_bytes(b"broken")
        third = ensure_example_project()
        self.assertEqual(len(third.roster), 37)
        self.assertEqual(image_file.read_bytes(), example_data()[1])


if __name__ == "__main__":
    unittest.main()

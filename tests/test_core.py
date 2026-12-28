"""M1 核心层单元测试：不依赖 GUI、不联网。

运行：.venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from app.core.detect import FaceDetector, resolve_model_path
from app.core.project import Project, delete_project
from app.core.roster import parse_roster


def make_image(path: Path, width: int = 640, height: int = 480) -> Path:
    """写图同样要走 imencode，避免中文路径下 cv2.imwrite 静默失败。"""
    img = np.full((height, width, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class RosterTests(unittest.TestCase):
    def test_paste_text_and_duplicates(self):
        people = parse_roster("张伟\n李娜\n张伟\n  王强  \n\n张伟")
        self.assertEqual([p.name for p in people],
                         ["张伟", "李娜", "张伟(2)", "王强", "张伟(3)"])
        self.assertEqual([p.id for p in people], ["n1", "n2", "n3", "n4", "n5"])

    def test_csv_and_txt_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "r.csv").write_text("赵敏,备注\n钱多多,备注\n", encoding="utf-8")
            (root / "r.txt").write_text("孙悦\n", encoding="utf-8")
            self.assertEqual([p.name for p in parse_roster(root / "r.csv")],
                             ["赵敏", "钱多多"])
            self.assertEqual([p.name for p in parse_roster(root / "r.txt")], ["孙悦"])

    def test_xlsx(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.xlsx"
            book = Workbook()
            sheet = book.active
            sheet.append(["陈晨"])
            sheet.append(["刘洋"])
            book.save(path)
            self.assertEqual([p.name for p in parse_roster(path)], ["陈晨", "刘洋"])


class ProjectTests(unittest.TestCase):
    def test_create_load_save_plaintext_no_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "年会"
            img = make_image(Path(tmp) / "IMG_001.jpg")
            project = Project.create(root, "2026 年会", [str(img)],
                                     parse_roster("张伟\n李娜"))
            project.save()

            data = json.loads((root / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(data["activity_name"], "2026 年会")
            self.assertEqual(len(data["photos"]), 1)
            self.assertEqual(len(data["roster"]), 2)
            text = (root / "project.json").read_text(encoding="utf-8")
            for forbidden in ("embedding", "feature", "vector", "descriptor"):
                self.assertNotIn(forbidden, text.lower())

            loaded = Project.load(root)
            self.assertEqual(loaded.activity_name, "2026 年会")
            self.assertEqual(len(loaded.photos), 1)
            self.assertEqual(len(loaded.roster), 2)
            self.assertTrue((root / "photos" / "IMG_001.jpg").is_file())

    def test_counts_and_add_person(self):
        from app.core.project import Box, Photo

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "活动"
            project = Project.create(root, "活动", [], parse_roster("甲\n乙\n丙"))
            self.assertEqual(project.counts(), (0, 0, 3))
            person = project.add_person("丁")
            self.assertEqual(project.counts(), (0, 0, 4))
            project.photos.append(Photo("photos/x.jpg", [
                Box("b1", 0, 0, 50, 50, project.roster[0].id),
                Box("b2", 60, 0, 50, 50, None),
            ]))
            self.assertEqual(project.counts(), (1, 1, 3))
            self.assertIsNotNone(person.id)

    def test_delete_project_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "活动"
            Project.create(root, "活动")
            delete_project(root)
            self.assertFalse(root.exists())
            with self.assertRaises(ValueError):
                delete_project(Path(tmp))

    def test_delete_project_with_log_attached(self):
        from app.core.log import attach_project_log, get_logger

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "活动"
            Project.create(root, "活动")
            attach_project_log(root)
            get_logger().info("写入一条日志")
            self.assertTrue((root / "logs" / "app.log").is_file())
            delete_project(root)
            self.assertFalse(root.exists())

    def test_merge_roster_keeps_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "活动"
            project = Project.create(root, "活动", [], parse_roster("甲\n乙"))
            added = project.merge_roster(parse_roster("乙\n丙"))
            self.assertEqual(added, 1)
            self.assertEqual([p.name for p in project.roster], ["甲", "乙", "丙"])


class DetectTests(unittest.TestCase):
    def test_model_bundled(self):
        self.assertTrue(resolve_model_path().is_file())

    def test_detect_blank_image_returns_plain_boxes(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = make_image(Path(tmp) / "blank.jpg")
            detector = FaceDetector()
            boxes = detector.detect(img)
            self.assertIsInstance(boxes, list)
            for box in boxes:
                self.assertEqual(set(box.keys()),
                                 {"id", "x", "y", "w", "h", "name_id"})
                self.assertIsNone(box["name_id"])

    def test_detect_chinese_path(self):
        """活动名含中文时项目路径必为 Unicode，必须能读图。"""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "2026年会" / "photos"
            folder.mkdir(parents=True)
            img = make_image(folder / "集体合影.jpg")
            boxes = FaceDetector().detect(img)
            self.assertIsInstance(boxes, list)

    def test_explicit_and_env_model_path(self):
        """显式参数 > 环境变量 > 随包内置。"""
        import os
        from app.core import detect
        with tempfile.TemporaryDirectory() as tmp:
            explicit = Path(tmp) / "a.onnx"
            env_path = Path(tmp) / "b.onnx"
            for path in (explicit, env_path):
                path.write_bytes(b"onnx")
            old = os.environ.get("GPA_YUNET_MODEL")
            os.environ["GPA_YUNET_MODEL"] = str(env_path)
            try:
                self.assertEqual(detect.resolve_model_path(explicit), explicit)
                self.assertEqual(detect.resolve_model_path(), env_path)
            finally:
                if old is None:
                    os.environ.pop("GPA_YUNET_MODEL", None)
                else:
                    os.environ["GPA_YUNET_MODEL"] = old

    def test_frozen_bundle_model_lookup(self):
        """PyInstaller 冻结后 sys._MEIPASS/assets 里的内置模型必须优先命中。"""
        import sys
        from app.core import detect
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "assets"
            assets.mkdir()
            target = assets / detect.MODEL_FILENAME
            target.write_bytes(b"onnx-frozen")
            had_meipass = hasattr(sys, "_MEIPASS")
            old_meipass = getattr(sys, "_MEIPASS", None)
            had_frozen = hasattr(sys, "frozen")
            old_frozen = getattr(sys, "frozen", None)
            sys._MEIPASS = tmp
            sys.frozen = True
            try:
                self.assertEqual(detect.bundle_roots()[0], Path(tmp))
                self.assertEqual(detect.resolve_model_path(), target)
            finally:
                if had_meipass:
                    sys._MEIPASS = old_meipass
                else:
                    del sys._MEIPASS
                if had_frozen:
                    sys.frozen = old_frozen
                else:
                    del sys.frozen


if __name__ == "__main__":
    unittest.main()

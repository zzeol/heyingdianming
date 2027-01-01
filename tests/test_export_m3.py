"""M3 渲染导出单测（offscreen，不弹真实窗口、不联网）。

覆盖：标签避让共用布局、导出图另存不覆盖原图、字号自适应、
未认出清单、CSV 核对表、导出一次提醒、征得同意提示、UI 集成。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

from app.core.export import (
    CONSENT_NOTICE, CSV_HEADERS, ExportReport, export_project,
    needs_reminder, reminder_text, unrecognized_checklist, write_csv_checklist,
)
from app.core.layout import conflict_count, intersects, plan_tag_layout
from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.render import (
    build_tags, font_size_for, layout_tags, load_font, measure_tag,
    render_annotated_image,
)
from app.core.roster import parse_roster
from app.ui.main_window import MainWindow


def make_image(path: Path, width: int = 400, height: int = 300) -> Path:
    Image.new("RGB", (width, height), (210, 180, 150)).save(path, "JPEG")
    return path


def make_project(base: Path) -> Project:
    """造一个含中文路径的项目：4 个框，前 2 个已标注，名单 4 人。"""
    image = make_image(base / "示例合影.jpg")
    root = base / "2026年会示例"
    project = Project.create(root, "2026年会示例", [str(image)],
                             parse_roster("张伟\n李娜\n王强\n刘洋"))
    project.photos[0].boxes = [
        Box("b1", 20, 20, 80, 80, project.roster[0].id),
        Box("b2", 130, 20, 80, 80, project.roster[1].id),
        Box("b3", 240, 20, 80, 80),
        Box("b4", 20, 140, 80, 80),
    ]
    project.save()
    return project


class LayoutTests(unittest.TestCase):
    def test_font_size_clamped_and_scales_with_box_width(self):
        self.assertEqual(font_size_for(10), 12)
        self.assertEqual(font_size_for(500), 32)
        self.assertGreater(font_size_for(120), font_size_for(60))

    def test_intersects(self):
        self.assertTrue(intersects((0, 0, 10, 10), (5, 5, 10, 10)))
        self.assertFalse(intersects((0, 0, 10, 10), (11, 0, 10, 10)))
        self.assertTrue(intersects((0, 0, 10, 10), (11, 0, 10, 10), margin=2))

    def test_plan_tag_layout_avoids_faces_and_other_tags(self):
        # 3×3 密集人脸网格，标签初始都在框下方，靠错位避让消化冲突
        faces = [(col * 60, row * 60, 50, 50) for row in range(3) for col in range(3)]
        bounds = (0, 0, 180, 260)
        items = []
        for x, y, w, h in faces:
            tag = (x, y + h + 2, 42, 16)
            items.append((tag, (x, y, w, h)))
        placed = plan_tag_layout(items, faces, bounds)
        self.assertEqual(len(placed), 9)
        self.assertEqual(conflict_count(placed, faces), 0)
        for x, y, w, h in placed:
            self.assertGreaterEqual(x, bounds[0])
            self.assertGreaterEqual(y, bounds[1])
            self.assertLessEqual(x + w, bounds[0] + bounds[2])
            self.assertLessEqual(y + h, bounds[1] + bounds[3])

    def test_measure_tag_and_system_font(self):
        font = load_font(20)
        self.assertIsNotNone(font)
        width, height = measure_tag("欧阳明月", 20)
        self.assertGreater(width, measure_tag("张伟", 20)[0])
        self.assertGreater(height, 20)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.project = make_project(Path(self.tmp.name))

    def test_build_tags_only_labeled_and_plain_names(self):
        photo = self.project.photos[0]
        specs = build_tags(photo, {p.id: p.name for p in self.project.roster})
        self.assertEqual([s.name for s in specs], ["张伟", "李娜"])
        self.assertTrue(all(s.size >= 12 and s.size <= 32 for s in specs))
        self.assertNotIn("未知", [s.name for s in specs])

    def test_layout_tags_zero_conflicts(self):
        photo = self.project.photos[0]
        faces = [(b.x, b.y, b.w, b.h) for b in photo.boxes]
        with Image.open(self.project.image_path(photo)) as image:
            bounds = (0, 0, *image.size)
        specs = build_tags(photo, {p.id: p.name for p in self.project.roster})
        placed = layout_tags(specs, faces, bounds)
        self.assertEqual(len(placed), 2)
        self.assertEqual(conflict_count(placed, faces), 0)

    def test_render_keeps_resolution_and_never_overwrites_original(self):
        photo = self.project.photos[0]
        original = self.project.image_path(photo)
        before = original.read_bytes()
        with Image.open(original) as image:
            size = image.size
        out = render_annotated_image(self.project, photo)
        self.assertEqual(out.name, "示例合影_已标注.jpg")
        self.assertEqual(out.parent.name, "导出结果")
        self.assertNotEqual(out, original)
        self.assertNotIn(out.parent, (self.project.root / "photos",))
        self.assertEqual(original.read_bytes(), before)
        with Image.open(out) as result:
            self.assertEqual(result.size, size)
            self.assertEqual(result.mode, "RGB")

    def test_export_report_and_csv(self):
        report = export_project(self.project, csv_checklist=True)
        self.assertIsInstance(report, ExportReport)
        self.assertEqual(len(report.image_paths), 1)
        self.assertEqual(report.counts, (2, 2, 2))
        self.assertEqual(report.notice, CONSENT_NOTICE)
        self.assertIsNotNone(report.csv_path)
        self.assertEqual(report.directory, report.image_paths[0].parent)
        text = report.csv_path.read_text(encoding="utf-8-sig")
        self.assertTrue(text.startswith("照片名,框序号,姓名,是否已确认"))
        self.assertIn("示例合影.jpg,3,,否", text)
        self.assertIn("示例合影.jpg,1,张伟,是", text)

    def test_export_without_csv(self):
        report = export_project(self.project, csv_checklist=False)
        self.assertIsNone(report.csv_path)
        self.assertFalse((self.project.root / "导出结果" / "核对表.csv").exists())

    def test_write_csv_headers_and_bom(self):
        path = write_csv_checklist(self.project)
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # UTF-8 BOM
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(lines[0].split(","), list(CSV_HEADERS))
        self.assertEqual(len(lines), 5)  # 表头 + 4 个框


class ExportFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.project = make_project(Path(self.tmp.name))

    def test_needs_reminder(self):
        self.assertFalse(needs_reminder(0, 0))
        self.assertTrue(needs_reminder(1, 0))
        self.assertTrue(needs_reminder(0, 1))
        self.assertIn("未标注", reminder_text(2, 3))
        self.assertIn("3", reminder_text(2, 3))

    def test_unrecognized_checklist(self):
        text = unrecognized_checklist(self.project)
        self.assertIn("未认出清单（共 2 张脸）", text)
        self.assertIn("第 3、4 个框", text)
        self.assertIn("名单剩余 2 人：王强、刘洋", text)
        self.assertNotIn("置信度", text)
        self.assertNotIn("未知", text)

    def test_checklist_when_everything_labeled(self):
        photo = self.project.photos[0]
        photo.boxes[2].name_id = self.project.roster[2].id
        photo.boxes[3].name_id = self.project.roster[3].id
        text = unrecognized_checklist(self.project)
        self.assertIn("全部人脸已标注", text)
        self.assertIn("名单无剩余", text)
        self.assertFalse(needs_reminder(*self.project.counts()[1:]))

    def test_consent_notice_is_hint_only(self):
        self.assertEqual(CONSENT_NOTICE,
                         "此图含姓名信息，转发前请确认已征得本人同意")
        # 不加水印、不脱敏：导出图与项目文件都不含这两类动作
        report = export_project(self.project)
        self.assertNotIn("水印", report.notice)
        self.assertNotIn("脱敏", report.notice)


class M3GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        self.project = make_project(Path(self.tmp.name))
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.project.root))

    def project_json(self) -> dict:
        return json.loads((self.project.root / "project.json").read_text(
            encoding="utf-8"))

    def test_export_actions_exist(self):
        self.assertEqual(self.window.windowTitle(), "合影大点名")
        self.assertTrue(self.window.act_export.isEnabled())
        self.assertTrue(self.window.act_csv.isCheckable())
        self.assertFalse(self.window.act_csv.isChecked())

    def test_csv_toggle_persists(self):
        self.window.act_csv.setChecked(True)
        self.assertTrue(self.project_json()["export_settings"]["csv_checklist"])
        self.window.act_csv.setChecked(False)
        self.assertFalse(self.project_json()["export_settings"]["csv_checklist"])

    def _fake_reminder(self, proceed: bool):
        """返回一个假的提醒弹窗与 QMessageBox 补丁。"""
        fake_box = MagicMock()
        go, back = MagicMock(), MagicMock()
        fake_box.addButton.side_effect = [go, back]
        fake_box.clickedButton.return_value = go if proceed else back
        factory = MagicMock(return_value=fake_box)
        return fake_box, go, factory

    def test_export_reminds_once_then_exports(self):
        _box, _go, factory = self._fake_reminder(proceed=True)
        dialog = MagicMock()
        with patch("app.ui.main_window.QMessageBox", factory), \
             patch("app.ui.main_window.ExportResultDialog", dialog):
            self.window.export_results()
        # 只弹了一次提醒（QMessageBox 构造一次），且未被阻断
        self.assertEqual(factory.call_count, 1)
        dialog.assert_called_once()
        report = dialog.call_args.args[0]
        self.assertEqual(len(report.image_paths), 1)
        self.assertTrue(report.image_paths[0].is_file())
        dialog.return_value.exec.assert_called_once()

    def test_export_reminder_can_go_back_without_blocking_app(self):
        _box, _go, factory = self._fake_reminder(proceed=False)
        dialog = MagicMock()
        with patch("app.ui.main_window.QMessageBox", factory), \
             patch("app.ui.main_window.ExportResultDialog", dialog):
            self.window.export_results()
        dialog.assert_not_called()
        self.assertFalse((self.project.root / "导出结果").exists())

    def test_no_reminder_when_all_labeled(self):
        # 窗口加载的是独立 Project 实例，要改窗口里那一份
        live = self.window.project
        photo = live.photos[0]
        photo.boxes[2].name_id = live.roster[2].id
        photo.boxes[3].name_id = live.roster[3].id
        live.save()
        dialog = MagicMock()
        factory = MagicMock()
        with patch("app.ui.main_window.QMessageBox", factory), \
             patch("app.ui.main_window.ExportResultDialog", dialog):
            self.window.export_results()
        factory.assert_not_called()
        dialog.assert_called_once()


if __name__ == "__main__":
    unittest.main()

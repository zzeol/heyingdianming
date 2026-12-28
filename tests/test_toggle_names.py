"""右侧「隐藏/显示姓名」按钮测试（查看原图模式，不影响数据与导出）。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest tests.test_toggle_names -v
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

from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.roster import parse_roster
from app.ui.main_window import MainWindow


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG 相对亮度对比度（1~21），>=4.5 才算正文可读。"""
    def lum(hex_color: str) -> float:
        rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
               for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def make_image(path: Path, width: int = 640, height: int = 480) -> Path:
    img = np.full((height, width, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class ToggleNamesTests(unittest.TestCase):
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
        project = Project.create(
            self.root, "活动", [str(img1), str(img2)],
            parse_roster("张伟\n李娜\n王强"))
        for photo in project.photos:
            photo.boxes = [Box("b1", 20, 20, 80, 80, "n1"),
                           Box("b2", 140, 20, 80, 80, "n2")]
        project.save()
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.root))
        self.window.show()
        QApplication.processEvents()
        self.canvas = self.window.canvas
        self.button = self.window.roster_panel.toggle_names_button

    def test_button_toggles_annotations_and_label(self):
        self.assertEqual(self.button.text(), "隐藏姓名")
        self.assertTrue(self.canvas.annotations_visible())
        self.assertTrue(all(it.isVisible() for it in self.canvas._box_items))
        self.assertTrue(all(it._tag is not None and it._tag.isVisible()
                            for it in self.canvas._box_items))

        self.button.click()
        self.assertEqual(self.button.text(), "显示姓名")
        self.assertTrue(self.button.isChecked())
        self.assertFalse(self.canvas.annotations_visible())
        self.assertTrue(all(not it.isVisible() for it in self.canvas._box_items))
        self.assertTrue(all(it._tag is not None and not it._tag.isVisible()
                            for it in self.canvas._box_items))

        self.button.click()
        self.assertEqual(self.button.text(), "隐藏姓名")
        self.assertFalse(self.button.isChecked())
        self.assertTrue(self.canvas.annotations_visible())
        self.assertTrue(all(it.isVisible() for it in self.canvas._box_items))
        self.assertTrue(all(it._tag is not None and it._tag.isVisible()
                            for it in self.canvas._box_items))

    def test_hidden_state_survives_photo_switch_and_keeps_data(self):
        before = (self.root / "project.json").read_bytes()
        self.button.click()
        self.window.photo_list.setCurrentRow(1)
        QApplication.processEvents()
        self.assertFalse(self.canvas.annotations_visible())
        self.assertTrue(all(not it.isVisible() for it in self.canvas._box_items))
        self.assertTrue(all(it._tag is not None and not it._tag.isVisible()
                            for it in self.canvas._box_items))
        self.assertEqual((self.root / "project.json").read_bytes(), before,
                         "查看原图只是视图开关，不应改动项目数据")

    def test_toggle_via_main_window_slot(self):
        self.window.toggle_names()
        self.assertFalse(self.canvas.annotations_visible())
        self.assertEqual(self.button.text(), "显示姓名")
        self.window.toggle_names()
        self.assertTrue(self.canvas.annotations_visible())
        self.assertEqual(self.button.text(), "隐藏姓名")

    def test_button_and_hint_text_contrast(self):
        qss = self.button.styleSheet()
        self.assertIn("background-color:#0052CC; color:#FFFFFF", qss,
                      "选中态必须显式指定白色前景，避免 Windows 主题蓝底黑字")
        states = [
            ("未选中", "#0052CC", "#FFFFFF"),
            ("未选中 hover", "#0052CC", "#E8F1FF"),
            ("未选中 pressed", "#0052CC", "#D6E6FF"),
            ("选中(显示姓名)", "#FFFFFF", "#0052CC"),
            ("选中 hover", "#FFFFFF", "#0044AA"),
            ("选中 pressed", "#FFFFFF", "#003888"),
        ]
        for name, fg, bg in states:
            ratio = contrast_ratio(fg, bg)
            self.assertGreaterEqual(ratio, 4.5, f"{name} 文字对比度不足: {ratio:.2f}")
        hint_qss = self.window.roster_panel.hint.styleSheet()
        self.assertIn("color:#4B5563", hint_qss)
        self.assertGreaterEqual(contrast_ratio("#4B5563", "#F3F3F3"), 4.5)


if __name__ == "__main__":
    unittest.main()

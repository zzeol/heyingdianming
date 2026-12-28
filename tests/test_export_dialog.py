"""导出结果对话框：「打开导出目录」按钮（offscreen，不弹真实窗口、不联网）。

覆盖：按钮存在与启用条件、点击指向导出目录、file:// 本地 URL 构造、
目录缺失/打开失败时给出可读提示而不静默无反应。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from app.core.export import ExportReport
from app.ui.export_dialog import ExportResultDialog, open_in_file_manager

_app = QApplication.instance() or QApplication([])


def make_report(directory: Path, with_images: bool = True) -> ExportReport:
    image = directory / "示例合影_已标注.jpg"
    image.write_bytes(b"fake-jpeg")
    csv = directory / "核对表.csv"
    csv.write_text("照片名,框序号,姓名,是否已确认\n", encoding="utf-8")
    return ExportReport(
        image_paths=[image] if with_images else [],
        csv_path=csv,
        checklist="未认出清单（共 0 张脸）\n全部人脸已标注。",
        counts=(4, 0, 0),
    )


class OpenDirectoryButtonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gpa_dlg_")
        self.directory = Path(self.tmp.name) / "导出结果"
        self.directory.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _button(self, dialog: ExportResultDialog) -> QPushButton:
        found = [b for b in dialog.findChildren(QPushButton)
                 if b.text() == "打开导出目录"]
        self.assertEqual(len(found), 1, "应且仅应有一个「打开导出目录」按钮")
        return found[0]

    def test_button_present_enabled_and_click_opens_export_directory(self):
        report = make_report(self.directory)
        dialog = ExportResultDialog(report)
        button = self._button(dialog)
        self.assertTrue(button.isEnabled())
        dialog.show()
        QApplication.processEvents()
        with patch("app.ui.export_dialog.open_in_file_manager",
                   return_value=True) as opener:
            button.click()
        opener.assert_called_once_with(self.directory)
        self.assertTrue(dialog.isVisible(), "点击后对话框应保持打开，便于继续复制清单")
        dialog.close()

    def test_helper_builds_local_file_url_only(self):
        with patch("app.ui.export_dialog.QDesktopServices") as services:
            services.openUrl.return_value = True
            self.assertTrue(open_in_file_manager(self.directory))
        url = services.openUrl.call_args.args[0]
        self.assertEqual(url.scheme(), "file")
        self.assertEqual(Path(url.toLocalFile()), self.directory)

    def test_no_export_directory_disables_button_and_warns(self):
        report = make_report(self.directory, with_images=False)
        dialog = ExportResultDialog(report)
        button = self._button(dialog)
        self.assertFalse(button.isEnabled())
        with patch("app.ui.export_dialog.open_in_file_manager") as opener, \
             patch("app.ui.export_dialog.QMessageBox.warning") as warning:
            dialog.open_export_directory()
        opener.assert_not_called()
        warning.assert_called_once()

    def test_open_failure_reports_manual_path(self):
        dialog = ExportResultDialog(make_report(self.directory))
        with patch("app.ui.export_dialog.open_in_file_manager",
                   return_value=False), \
             patch("app.ui.export_dialog.QMessageBox.warning") as warning:
            dialog.open_export_directory()
        warning.assert_called_once()
        self.assertIn(str(self.directory), warning.call_args.args[2])


if __name__ == "__main__":
    unittest.main()

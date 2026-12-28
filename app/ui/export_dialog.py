"""导出结果展示（M3）：文件清单、可复制未认出清单、征得同意提示。

对应决策：
- 分支 4④：导出时给出一份可复制的未认出清单
- 分支 6⑤：不自动脱敏、不加水印，只给一句征得同意提示，只提示不阻断
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout,
)

from ..core.export import ExportReport


def open_in_file_manager(directory: Path) -> bool:
    """用系统文件管理器打开本地目录（本地 file:// URL，不发起网络请求）。

    单独成函数便于测试替身：断言点击确实指向导出目录，而不真的弹资源管理器。
    """
    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))))


class ExportResultDialog(QDialog):
    """非阻断的结果窗口：看完关掉即可，不强制任何后续动作。"""

    def __init__(self, report: ExportReport, parent=None):
        super().__init__(parent)
        self.report = report
        self.setWindowTitle("导出完成")
        self.resize(520, 420)

        layout = QVBoxLayout(self)
        labeled, unlabeled, remaining = report.counts
        files = [path.name for path in report.image_paths]
        if report.csv_path:
            files.append(report.csv_path.name)
        directory = str(report.directory) if report.directory else ""

        summary = QLabel(
            f"已导出 {len(report.image_paths)} 张标注图"
            f"（已标 {labeled} / 未标 {unlabeled} / 名单剩余 {remaining}）\n"
            f"位置：{directory}\n"
            f"文件：{'、'.join(files) if files else '（无）'}"
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)

        layout.addWidget(QLabel("未认出清单（可全选复制，发给参与者核对）："))
        self.checklist = QPlainTextEdit()
        self.checklist.setReadOnly(True)
        self.checklist.setPlainText(report.checklist)
        layout.addWidget(self.checklist, 1)

        notice = QLabel(report.notice)
        notice.setWordWrap(True)
        notice.setStyleSheet("color: #B54708; font-weight: 600;")
        layout.addWidget(notice)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        copy_button = QPushButton("复制清单")
        buttons.addButton(copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        copy_button.clicked.connect(self.copy_checklist)
        self.open_dir_button = QPushButton("打开导出目录")
        self.open_dir_button.setToolTip("在文件管理器中打开「导出结果」文件夹")
        self.open_dir_button.setEnabled(
            bool(directory) and Path(directory).is_dir())
        buttons.addButton(self.open_dir_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.open_dir_button.clicked.connect(self.open_export_directory)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def copy_checklist(self) -> None:
        QGuiApplication.clipboard().setText(self.report.checklist)
        self.checklist.selectAll()
        self.checklist.setFocus(Qt.FocusReason.OtherFocusReason)

    def open_export_directory(self) -> None:
        """打开导出结果所在文件夹；打开失败要明说，不能静默无反应。"""
        directory = self.report.directory
        if directory is None or not directory.is_dir():
            QMessageBox.warning(self, "无法打开", "导出目录不存在，请重新导出一次。")
            return
        if not open_in_file_manager(directory):
            QMessageBox.warning(
                self, "无法打开",
                f"系统文件管理器未响应，请手动打开：\n{directory}")

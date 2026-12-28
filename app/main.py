"""应用入口。"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .core.log import get_logger
from .ui.app_icon import window_icon
from .ui.main_window import MainWindow
from .version import APP_NAME, AUTHOR, version_tag


def main() -> int:
    project_arg = sys.argv[1] if len(sys.argv) > 1 else None
    app = QApplication(sys.argv)
    app.setWindowIcon(window_icon())
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(version_tag())
    app.setOrganizationName(AUTHOR)
    window = MainWindow()
    window.show()
    if project_arg:
        window.open_folder(project_arg)
    else:
        window.open_example()
    get_logger().info(f"{APP_NAME} {version_tag()} 启动")
    return app.exec()

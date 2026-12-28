"""窗口图标：把 assets/app_icon.ico 提供给 Qt 主窗口与对话框。

PyInstaller 的 icon= 只写入 exe 的 Windows 文件图标，不会自动成为 Qt 窗口
标题栏图标；运行时须显式加载并调用 setWindowIcon。
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon

ICO_REL = "assets/app_icon.ico"


def icon_path() -> Path | None:
    """按冻结版 → 源码版的顺序定位多尺寸 ICO，兼容中文路径。"""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / ICO_REL)
    # app/ui/app_icon.py -> parents[2] 即项目根目录
    candidates.append(Path(__file__).resolve().parents[2] / ICO_REL)
    exe_dir = Path(sys.executable).resolve().parent
    candidates.extend((exe_dir / ICO_REL, exe_dir / "_internal" / ICO_REL))
    for path in candidates:
        if path.is_file():
            return path
    return None


def window_icon() -> QIcon:
    path = icon_path()
    return QIcon(str(path)) if path else QIcon()

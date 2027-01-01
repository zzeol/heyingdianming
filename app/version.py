"""产品元数据唯一来源：版本号（SemVer）与作者。

升版本只改 ``__version__`` 一行，改作者只改 ``AUTHOR`` 一行，其余位置全部派生：
窗口「关于」与状态栏、安装包/便携版文件名、NSIS 注册表 DisplayVersion 与
Publisher、安装许可页、exe 的文件版本资源、合规自检。

规则：
- 修订号 +1：修 bug、改文案、打包链路调整，功能不变（如 1.0.0 → 1.0.1）
- 次版本 +1：新增向后兼容的功能（如 1.0.1 → 1.1.0）
- 主版本 +1：项目文件格式或交互不兼容的改动（如 1.1.0 → 2.0.0）
"""
from __future__ import annotations

import re

APP_NAME = "合影点名"
WINDOW_TITLE = "合影大点名"  # 主窗口标题，与产品名独立
AUTHOR = "荆水龙泉"
__version__ = "1.0.0"
COPYRIGHT = f"Copyright (C) 2026 {AUTHOR}"

_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def version_tag() -> str:
    """带 v 前缀的版本号，用于文件名、界面显示。"""
    return "v" + __version__


def version_tuple() -> tuple[int, int, int]:
    if not _SEMVER.match(__version__):
        raise ValueError(f"版本号不符合 SemVer：{__version__!r}")
    return tuple(int(part) for part in __version__.split("."))  # type: ignore[return-value]


def file_version() -> str:
    """Windows 版本资源用的 4 段版本串（第 4 段恒为 0）。"""
    return ".".join(str(part) for part in (*version_tuple(), 0))


def file_version_tuple() -> str:
    """VSVersionInfo / VIProductVersion 里的元组字面量。"""
    return "(" + ", ".join(str(part) for part in (*version_tuple(), 0)) + ")"

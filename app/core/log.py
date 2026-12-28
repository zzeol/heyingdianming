"""本地纯文本日志：零遥测、不联网、不记录照片内容与姓名。"""
from __future__ import annotations

import io
import logging
import sys
from pathlib import Path

_LOGGER_NAME = "group_photo_annotator"
_FORMAT = "%(asctime)s %(levelname)s %(message)s"


def get_logger() -> logging.Logger:
    logger = logging.getLogger(_LOGGER_NAME)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        # PyInstaller --noconsole 下 sys.stderr 可能为 None，用内存流兜底，
        # 保证零遥测（绝不落盘到系统临时目录、绝不联网）。
        stream = sys.stderr if sys.stderr is not None else io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter(_FORMAT))
        logger.addHandler(handler)
    return logger


def detach_project_log() -> None:
    """释放项目日志文件句柄（删除项目前必须调用，否则 Windows 下文件被占用）。"""
    logger = get_logger()
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler):
            logger.removeHandler(handler)
            handler.close()


def attach_project_log(project_dir: str | Path) -> Path:
    """把文件日志挂到活动项目文件夹内的 logs/app.log。"""
    logger = get_logger()
    log_path = Path(project_dir) / "logs" / "app.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    detach_project_log()

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(file_handler)
    return log_path

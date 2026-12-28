"""人脸检测：OpenCV YuNet，只做 detection，绝不产出特征向量。

- 模型随包内置于 assets/face_detection_yunet_2023mar.onnx
- 置信度阈值偏低，宁可多框让人手动删，不做最小脸尺寸自动丢弃
- 纯 CPU 推理；长边缩放后检测，坐标还原到原图分辨率
- 不加载任何特征提取 / 身份比对模型
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

from .log import get_logger
from .project import Box, new_id

MODEL_FILENAME = "face_detection_yunet_2023mar.onnx"
_PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def bundle_roots() -> list[Path]:
    """返回可能存放内置模型的根目录，按优先级排列。

    开发态：项目根目录（含 assets/）。
    PyInstaller 单目录包：sys._MEIPASS 指向 _internal/，模型随 add-data 放在
    _internal/assets/；同时兼容把 assets/ 直接放在 exe 同级目录的部署方式。
    """
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    roots.append(_PACKAGE_ROOT)
    seen: set[Path] = set()
    return [r for r in roots if not (r in seen or seen.add(r))]


def resolve_model_path(explicit: str | Path | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("GPA_YUNET_MODEL")
    if env:
        candidates.append(Path(env))
    for root in bundle_roots():
        candidates.append(root / "assets" / MODEL_FILENAME)
        candidates.append(root / MODEL_FILENAME)
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        f"未找到 YuNet 模型 {MODEL_FILENAME}；已查找："
        + "、".join(str(root / "assets") for root in bundle_roots())
        + "，或设置环境变量 GPA_YUNET_MODEL"
    )


class ModelLoadError(RuntimeError):
    """模型无法被 OpenCV 加载（含 Windows 中文路径问题）。"""


def _ascii_model_path(path: Path) -> Path:
    """让 OpenCV 能读到放在非 ASCII 路径下的 ONNX 模型。

    Windows 上 OpenCV DNN 用 ANSI 文件 API 打开 ONNX，路径含中文（例如装到
    「%LOCALAPPDATA%\\合影点名」）会报 "Can't read ONNX file"。
    这里把模型按内容哈希缓存到纯 ASCII 临时目录后返回，仅复制模型本身，
    不含任何照片/名单/用户数据；路径已是 ASCII 时原样返回，零额外 IO。
    """
    if str(path).isascii():
        return path
    candidates = [Path(tempfile.gettempdir()),
                  Path(os.environ.get("SystemRoot", "C:/Windows")) / "Temp"]
    base = next((c for c in candidates if str(c).isascii() and c.is_dir()), None)
    if base is None:
        raise ModelLoadError("找不到纯 ASCII 临时目录来加载人脸检测模型")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()[:16]
    cache = base / "gpa_yunet_model"
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / f"{digest}_{MODEL_FILENAME}"
    if not dst.is_file() or dst.stat().st_size != len(data):
        tmp = cache / f"{digest}.tmp"
        tmp.write_bytes(data)
        tmp.replace(dst)
    return dst


def _read_image(path: str | Path):
    """支持中文/Unicode 路径读图（cv2.imread 在 Windows 上不支持非 ASCII 路径）。"""
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


class FaceDetector:
    def __init__(self, model_path: str | Path | None = None,
                 score_threshold: float = 0.55,
                 nms_threshold: float = 0.3,
                 top_k: int = 5000,
                 max_side: int = 2000):
        self.model_path = resolve_model_path(model_path)
        self.max_side = max_side
        model = _ascii_model_path(self.model_path)
        try:
            self.detector = cv2.FaceDetectorYN.create(
                str(model), "", (320, 320),
                score_threshold, nms_threshold, top_k,
            )
        except cv2.error as exc:
            raise ModelLoadError(f"无法加载人脸检测模型：{exc}") from exc

    def detect(self, image: str | Path | np.ndarray) -> list[dict]:
        """返回框坐标字典列表，无任何特征向量字段。"""
        if isinstance(image, (str, Path)):
            img = _read_image(image)
            if img is None:
                raise ValueError(f"无法读取图片：{image}")
        else:
            img = image
        height, width = img.shape[:2]
        scale = min(1.0, self.max_side / max(height, width))
        small_w, small_h = int(round(width * scale)), int(round(height * scale))
        small = cv2.resize(img, (small_w, small_h)) if scale < 1.0 else img
        self.detector.setInputSize((small_w, small_h))
        _, faces = self.detector.detect(small)
        if faces is None or len(faces) == 0:
            return []
        result = []
        for face in faces:
            x, y, w, h = (float(value) / scale for value in face[:4])
            xi, yi, wi, hi = (int(round(value)) for value in (x, y, w, h))
            wi, hi = max(wi, 1), max(hi, 1)
            result.append({"id": new_id("b"), "x": xi, "y": yi,
                           "w": wi, "h": hi, "name_id": None})
        return result

    def detect_as_boxes(self, image: str | Path | np.ndarray) -> list[Box]:
        return [Box(**item) for item in self.detect(image)]


def detect_logged(detector: FaceDetector, image: str | Path) -> list[Box]:
    """带耗时日志的检测入口；日志只记数量，不记路径与姓名。"""
    started = time.perf_counter()
    boxes = detector.detect_as_boxes(image)
    elapsed = time.perf_counter() - started
    get_logger().info("检测完成：框 %d 个，耗时 %.2fs", len(boxes), elapsed)
    return boxes

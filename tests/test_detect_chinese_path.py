"""Windows 中文安装路径下 YuNet 模型加载的回归测试（不联网）。

真实缺陷：装到「%LOCALAPPDATA%\\合影点名」后，OpenCV DNN 用 ANSI
文件 API 读 ONNX 报 "Can't read ONNX file"，抛未捕获的 cv2.error，导致导入
照片后自动检测静默失败（0 个框、日志无「检测完成」）。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core import detect  # noqa: E402

MODEL = ROOT / "assets" / detect.MODEL_FILENAME
SAMPLE = ROOT / "_demo" / "示例合影.jpg"


class ChinesePathModelTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(MODEL.is_file(), "缺少内置 YuNet 模型")
        self.assertTrue(SAMPLE.is_file(), "缺少示例合影")

    def test_ascii_path_is_returned_unchanged(self):
        self.assertEqual(detect._ascii_model_path(MODEL), MODEL)

    @unittest.skipUnless(os.name == "nt", "中文路径问题只在 Windows 上出现")
    def test_chinese_install_path_detects_faces(self):
        """模拟安装到中文目录：模型能加载，且能检出示例合影里的人脸。"""
        with tempfile.TemporaryDirectory(prefix="集体合影安装_") as tmp:
            zh_dir = Path(tmp) / "合影点名" / "_internal" / "assets"
            zh_dir.mkdir(parents=True)
            zh_model = zh_dir / detect.MODEL_FILENAME
            shutil.copyfile(MODEL, zh_model)
            self.assertFalse(str(zh_model).isascii())

            detector = detect.FaceDetector(model_path=zh_model)
            self.assertEqual(detector.model_path, zh_model)
            boxes = detector.detect(SAMPLE)
            self.assertGreater(len(boxes), 0)
            self.assertTrue(all(b["name_id"] is None and b["w"] > 0 for b in boxes))

            cached = detect._ascii_model_path(zh_model)
            self.assertTrue(str(cached).isascii())
            self.assertEqual(cached.read_bytes(), MODEL.read_bytes())

    @unittest.skipUnless(os.name == "nt", "中文路径问题只在 Windows 上出现")
    def test_broken_model_raises_readable_error(self):
        """模型损坏时抛 ModelLoadError(RuntimeError)，不抛未捕获的 cv2.error。"""
        with tempfile.TemporaryDirectory(prefix="集体合影损坏_") as tmp:
            bad = Path(tmp) / "中文目录" / detect.MODEL_FILENAME
            bad.parent.mkdir(parents=True)
            bad.write_bytes(b"not an onnx file")
            with self.assertRaises(detect.ModelLoadError) as ctx:
                detect.FaceDetector(model_path=bad)
            self.assertIsInstance(ctx.exception, RuntimeError)
            self.assertIn("无法加载人脸检测模型", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

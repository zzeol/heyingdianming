"""M4 合规自检的回归测试（不联网）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import selfcheck  # noqa: E402


class SelfCheckTests(unittest.TestCase):
    def test_network_pattern_really_detects(self):
        """防止自检因正则写错而永远通过。"""
        samples = [
            "import requests",
            "from urllib import request",
            "    import socket",
            "resp = urlopen(url)",
            "mgr = QNetworkAccessManager()",
            "r = requests.get(url)",
            "s = socket.socket()",
            "import httpx",
        ]
        for line in samples:
            with self.subTest(line=line):
                self.assertTrue(selfcheck.NETWORK_PATTERN.search(line))

    def test_network_pattern_ignores_prose(self):
        for line in ["# 零遥测、不联网", '"""不引入任何网络请求库调用"""',
                     "get_logger().info('应用启动')"]:
            with self.subTest(line=line):
                self.assertFalse(selfcheck.NETWORK_PATTERN.search(line))

    def test_business_sources_have_no_network_calls(self):
        self.assertEqual(selfcheck.scan_sources(), [])

    def test_feature_field_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIn("缺少", " ".join(selfcheck.has_feature_fields(root)))
            (root / "project.json").write_text(
                '{"roster": [], "photos": []}', encoding="utf-8")
            self.assertEqual(selfcheck.has_feature_fields(root), [])
            (root / "project.json").write_text(
                '{"roster": [], "photos": [], "embedding": [0.1]}', encoding="utf-8")
            hits = " ".join(selfcheck.has_feature_fields(root))
            self.assertIn("embedding", hits)

    def test_source_model_and_license_present(self):
        self.assertTrue((ROOT / "assets" / selfcheck.MODEL_NAME).is_file())
        self.assertTrue((ROOT / selfcheck.LICENSE_FILE).is_file())

    def test_license_page_is_clean_plain_text(self):
        """许可页必须是纯文本，不能把含表格/反引号的 Markdown 直接塞给 RichEdit。"""
        self.assertEqual(selfcheck.license_page_problems(), [])
        text = selfcheck.LICENSE_PAGE.read_text(encoding="utf-8-sig")
        self.assertIn("安装许可协议", text)
        self.assertIn("第三方开源组件", text)
        self.assertIn("THIRD_PARTY_LICENSES.md", text)
        for mark in ("|", "`", "# "):
            self.assertNotIn(mark, text)

    def test_normalized_license_page_has_bom_and_crlf(self):
        """NSIS Unicode 许可页乱码根因：无 BOM 的 UTF-8 被按 GBK 解读。"""
        import make_installer
        path = make_installer.normalize_license_text()
        data = path.read_bytes()
        self.assertTrue(data.startswith(make_installer.UTF8_BOM))
        body = data[len(make_installer.UTF8_BOM):].decode("utf-8")
        self.assertNotIn("\n", body.replace("\r\n", ""))
        self.assertNotIn("\r", body.replace("\r\n", ""))
        self.assertGreater(body.count("\r\n"), 10)
        self.assertIn("合影点名", body)
        self.assertEqual(selfcheck.license_page_problems(), [])

    def test_license_page_check_really_detects_missing_bom(self):
        """防止编码自检永远通过。"""
        import make_installer
        staged = make_installer.normalize_license_text()
        original = staged.read_bytes()
        try:
            staged.write_bytes(original[len(make_installer.UTF8_BOM):])
            hits = " ".join(selfcheck.license_page_problems())
            self.assertIn("BOM", hits)
        finally:
            staged.write_bytes(original)
        self.assertEqual(selfcheck.license_page_problems(), [])

    def test_dist_layout_model_resolves_like_frozen(self):
        """用真实 dist 布局模拟冻结环境，验证内置模型可被定位并加载。"""
        internal = ROOT / "dist" / "GroupPhotoAnnotator" / "_internal"
        if not internal.is_dir():
            self.skipTest("尚未运行 build.py")
        from app.core.detect import FaceDetector, resolve_model_path
        had_meipass = hasattr(sys, "_MEIPASS")
        old_meipass = getattr(sys, "_MEIPASS", None)
        had_frozen = hasattr(sys, "frozen")
        old_frozen = getattr(sys, "frozen", None)
        sys._MEIPASS = str(internal)
        sys.frozen = True
        try:
            self.assertEqual(resolve_model_path(),
                             internal / "assets" / selfcheck.MODEL_NAME)
            self.assertTrue(FaceDetector().model_path.is_file())
        finally:
            if had_meipass:
                sys._MEIPASS = old_meipass
            else:
                del sys._MEIPASS
            if had_frozen:
                sys.frozen = old_frozen
            else:
                del sys.frozen

    def test_dist_bundle_if_built(self):
        files = selfcheck.dist_files()
        if not files:
            self.skipTest("尚未运行 build.py")
        names = {p.name for p in files}
        self.assertIn("GroupPhotoAnnotator.exe", names)
        self.assertIn(selfcheck.MODEL_NAME, names)
        self.assertIn(selfcheck.LICENSE_FILE, names)
        self.assertFalse([p for p in files
                          if p.suffix.lower() in (".ttf", ".ttc", ".otf")])
        self.assertLessEqual(selfcheck.dir_size_mb(files), 300)


if __name__ == "__main__":
    unittest.main()

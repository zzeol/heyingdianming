"""应用图标一致性测试（矢量母版 → 多尺寸 ICO → exe / NSIS 接入）。

运行：.venv/Scripts/python.exe -m unittest tests.test_icon -v
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import selfcheck  # noqa: E402


class IconTests(unittest.TestCase):
    def setUp(self):
        self.svg = ROOT / "assets" / "app_icon.svg"
        self.ico = ROOT / "assets" / "app_icon.ico"

    def test_vector_master_and_ico_exist(self):
        self.assertTrue(self.svg.is_file())
        self.assertTrue(self.ico.is_file())
        text = self.svg.read_text(encoding="utf-8")
        for token in ("linearGradient", "circle", "姓名标签牌", "人脸检测四角取景框"):
            self.assertIn(token, text)

    def test_ico_has_full_windows_size_set(self):
        with Image.open(self.ico) as image:
            self.assertEqual(image.format, "ICO")
            sizes = set(image.info.get("sizes") or [])
        self.assertTrue({(16, 16), (24, 24), (32, 32), (48, 48),
                         (64, 64), (128, 128), (256, 256)}.issubset(sizes),
                        f"实际尺寸：{sorted(sizes)}")

    def test_16px_and_256px_are_visible_and_blue(self):
        with Image.open(self.ico) as image:
            master = image.convert("RGBA")        # 256px 主帧
        alpha = master.getchannel("A")
        self.assertEqual(alpha.getextrema()[1], 255)
        opaque = sum(1 for a in alpha.getdata() if a > 200)
        self.assertGreater(opaque, 256 * 256 * 0.5, "圆角方形主体应占大部分面积")
        top = master.getpixel((128, 16))
        self.assertGreater(top[2], top[0])                    # 蓝色底
        self.assertGreater(top[3], 200)
        thumb = master.resize((16, 16), Image.Resampling.LANCZOS)
        blue_pixels = sum(1 for r, g, b, a in thumb.getdata()
                          if a > 200 and b > r + 40)
        self.assertGreater(blue_pixels, 100, "16px 缩略图应保持蓝色主体可辨")

    def test_build_spec_and_installer_wired(self):
        spec = (ROOT / "build.spec").read_text(encoding="utf-8")
        self.assertIn("assets/app_icon.ico", spec)
        self.assertIn("icon=ICON", spec)
        nsi = (ROOT / "tools" / "installer.nsi").read_text(encoding="utf-8-sig")
        self.assertIn("!ifndef APPICON", nsi)
        self.assertIn('!define MUI_ICON "${APPICON}"', nsi)
        self.assertIn('!define MUI_UNICON "${APPICON}"', nsi)
        self.assertIn('Icon "${APPICON}"', nsi)
        self.assertIn('UninstallIcon "${APPICON}"', nsi)
        shortcut_lines = [ln.strip() for ln in nsi.splitlines()
                          if ln.strip().startswith("CreateShortCut") and "${APPNAME}.lnk" in ln]
        self.assertEqual(len(shortcut_lines), 2, "桌面与开始菜单各有一个启动快捷方式")
        for ln in shortcut_lines:
            self.assertIn('"$INSTDIR\\GroupPhotoAnnotator.exe" 0', ln,
                          "快捷方式必须显式指定 exe 为图标源，否则显示文件夹图标")
        maker = (ROOT / "tools" / "make_installer.py").read_text(encoding="utf-8")
        self.assertIn("/DAPPICON=", maker)
        self.assertEqual(nsi.count(b"\r\r\n") if isinstance(nsi, bytes) else 0, 0)

    def test_window_icon_loaded_and_wired(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from app.ui.app_icon import icon_path, window_icon
        from app.ui.main_window import MainWindow

        self.assertEqual(icon_path(), self.ico)
        app = QApplication.instance() or QApplication([])
        icon = window_icon()
        self.assertFalse(icon.isNull())
        pixmap = icon.pixmap(32, 32)
        self.assertFalse(pixmap.isNull())
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "window_icon.png"
            self.assertTrue(pixmap.save(str(png)))
            with Image.open(png) as im:
                r, g, b = im.convert("RGB").getpixel((16, 2))
                self.assertGreater(b, r + 40, "窗口图标应保留蓝色徽章主体")
        window = MainWindow()
        self.addCleanup(window.close)
        self.assertFalse(window.windowIcon().isNull())
        app_source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("setWindowIcon(window_icon())", app_source)
        spec = (ROOT / "build.spec").read_text(encoding="utf-8")
        self.assertIn("('assets/app_icon.ico', 'assets')", spec)

    def test_selfcheck_catches_missing_or_unwired_icon(self):
        problems = selfcheck.icon_problems(ROOT)
        self.assertEqual(problems, [], f"当前项目应通过：{problems}")
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp)
            for rel in ("assets", "tools", "app", "app/ui", "app/core",
                        "dist", "dist/GroupPhotoAnnotator", "tests", "_demo", "nsis"):
                (fake / rel).mkdir(parents=True, exist_ok=True)
            for rel in ("build.spec", "build.py", "run.py", "tools/installer.nsi",
                        "tools/make_installer.py", "tools/make_portable.py",
                        "tools/selfcheck.py", "tools/license_page.txt",
                        "THIRD_PARTY_LICENSES.md", "assets/app_icon.svg",
                        "assets/app_icon.ico", "assets/face_detection_yunet_2023mar.onnx",
                        "app/main.py", "app/ui/app_icon.py", "app/ui/main_window.py"):
                src = ROOT / rel
                if src.is_file():
                    shutil.copy2(src, fake / rel)
            self.assertEqual(selfcheck.icon_problems(fake), [])
            (fake / "assets" / "app_icon.ico").unlink()
            caught = selfcheck.icon_problems(fake)
            self.assertTrue(any("ICO" in msg or "图标" in msg for msg in caught),
                            f"删掉 ICO 后自检应报错：{caught}")
            shutil.copy2(self.ico, fake / "assets" / "app_icon.ico")
            nsi = fake / "tools" / "installer.nsi"
            nsi.write_bytes(nsi.read_bytes().replace(
                b'Icon "${APPICON}"', b'; Icon removed'))
            self.assertTrue(any("installer.nsi" in msg
                                for msg in selfcheck.icon_problems(fake)))
            shutil.copy2(ROOT / "tools" / "installer.nsi", nsi)
            nsi.write_bytes(nsi.read_bytes().replace(
                b'"" "$INSTDIR\\GroupPhotoAnnotator.exe" 0', b'""'))
            self.assertTrue(any("快捷方式" in msg
                                for msg in selfcheck.icon_problems(fake)))


if __name__ == "__main__":
    unittest.main()

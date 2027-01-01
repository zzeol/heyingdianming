"""版本号单一来源与全局一致性回归测试（离线）。

覆盖：SemVer 格式与派生值、界面可见、打包文件名/NSIS/许可页/文件版本资源同源、
自检能抓到「某处又硬编码了版本号」和「交付物版本不符」这类回归。
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from app.version import (APP_NAME, WINDOW_TITLE, __version__, file_version,  # noqa: E402
                         file_version_tuple, version_tag, version_tuple)
import selfcheck  # noqa: E402


class VersionSourceTests(unittest.TestCase):
    def test_semver_format(self):
        self.assertRegex(__version__, r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
        self.assertEqual(len(version_tuple()), 3)
        self.assertEqual(version_tag(), "v" + __version__)
        self.assertEqual(file_version(), __version__ + ".0")
        self.assertEqual(
            file_version_tuple(),
            "(" + __version__.replace(".", ", ") + ", 0)")

    def test_app_package_exports_version(self):
        import app
        self.assertEqual(app.__version__, __version__)
        self.assertEqual(app.APP_NAME, APP_NAME)

    def test_single_definition_in_source(self):
        text = (ROOT / "app" / "version.py").read_text(encoding="utf-8")
        found = re.findall(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]",
                           text, re.MULTILINE)
        self.assertEqual(found, [__version__])


class VersionConsistencyTests(unittest.TestCase):
    def test_real_project_is_consistent(self):
        self.assertEqual(selfcheck.version_consistency_problems(), [])
        self.assertEqual(selfcheck.current_version(), __version__)

    def _fake_root(self, version: str = "1.2.3") -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "app").mkdir()
        (root / "tools" / "build").mkdir(parents=True)
        (root / "dist").mkdir()
        (root / "app" / "version.py").write_text(
            f'__version__ = "{version}"\n', encoding="utf-8")
        (root / "tools" / "license_page.txt").write_text("标题\n", encoding="utf-8")
        return root

    def test_detects_hardcoded_version_in_nsi(self):
        """防止自检永远通过：NSIS 里写死版本号必须被抓到。"""
        root = self._fake_root()
        nsi = root / "tools" / "installer.nsi"
        nsi.write_text('!define APPVERSION "1.2.3"\n', encoding="utf-8")
        hits = " ".join(selfcheck.version_consistency_problems(root))
        self.assertIn("硬编码版本号", hits)
        self.assertIn("installer.nsi", hits)

    def test_detects_stale_deliverable_and_license(self):
        root = self._fake_root()
        (root / "dist" / "合影点名_安装包_v1.0.0.exe").write_bytes(b"x")
        staged = root / "tools" / "build" / "license_page.txt"
        staged.write_text("标题\r\n版本：v1.0.0\r\n", encoding="utf-8")
        hits = " ".join(selfcheck.version_consistency_problems(root))
        self.assertIn("交付物版本与版本源不符", hits)
        self.assertIn("安装许可页", hits)

    def test_detects_invalid_semver(self):
        root = self._fake_root("1.02.3")
        hits = " ".join(selfcheck.version_consistency_problems(root))
        self.assertIn("SemVer", hits)

    def test_clean_fake_root_passes(self):
        root = self._fake_root()
        self.assertEqual(selfcheck.version_consistency_problems(root), [])


class VersionUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_window_shows_version_without_changing_title(self):
        from app.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.close)
        self.assertEqual(w.windowTitle(), WINDOW_TITLE)
        self.assertEqual(w.version_label.text(), version_tag())
        self.assertIn(version_tag(), w.about_text())
        self.assertIn(APP_NAME, w.about_text())
        self.assertIn("离线", w.about_text())
        from PySide6.QtWidgets import QToolBar
        toolbar_actions = [a.text() for tb in w.findChildren(QToolBar)
                           for a in tb.actions()]
        self.assertIn("关于", toolbar_actions)


class VersionPackagingTests(unittest.TestCase):
    def test_deliverable_names_derived_from_version(self):
        import make_installer
        import make_portable
        self.assertEqual(make_installer.OUTFILE.name,
                         f"{APP_NAME}_安装包_{version_tag()}.exe")
        self.assertEqual(make_portable.OUT.name,
                         f"{APP_NAME}_便携版_{version_tag()}.zip")
        self.assertEqual(make_portable.TOP, APP_NAME)
        self.assertEqual(make_installer.__version__, __version__)

    def test_nsi_takes_version_from_command_line(self):
        text = (ROOT / "tools" / "installer.nsi").read_text(encoding="utf-8-sig")
        self.assertIsNone(selfcheck.VERSION_LITERAL.search(text))
        self.assertIn("!ifndef APPVERSION", text)
        self.assertIn('VIProductVersion "${APPVERSION}.0"', text)
        self.assertIn('"DisplayVersion" "${APPVERSION}"', text)
        self.assertIn("Caption", text)

    def test_license_page_version_is_injected(self):
        import make_installer
        staged = make_installer.normalize_license_text()
        body = staged.read_bytes().decode("utf-8-sig")
        self.assertIn(f"版本：{version_tag()}", body)
        self.assertIn(APP_NAME, body)
        # 源文本不再写死本产品版本号
        source = make_installer.LICENSE.read_text(encoding="utf-8-sig")
        self.assertNotIn(version_tag(), source)
        self.assertIn("安装许可协议", source)

    def test_file_version_info_matches_source(self):
        import build
        path = build.write_version_info()
        text = path.read_text(encoding="utf-8")
        self.assertIn(f"filevers={file_version_tuple()}", text)
        self.assertIn(f"'ProductVersion', '{__version__}'", text)
        self.assertIn(f"StringStruct('FileDescription', '{APP_NAME}')", text)
        self.assertEqual(selfcheck.version_consistency_problems(), [])


if __name__ == "__main__":
    unittest.main()

"""作者「荆水龙泉」单一来源与全局一致性回归测试（离线）。

覆盖：元数据唯一定义、关于对话框、NSIS 注册表 Publisher / 版本资源、
安装许可页注入，以及自检能抓到「某处又写回 local 或写错作者」。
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

from app.version import APP_NAME, AUTHOR, COPYRIGHT, WINDOW_TITLE, version_tag  # noqa: E402
import selfcheck  # noqa: E402


class AuthorSourceTests(unittest.TestCase):
    def test_author_value_and_copyright(self):
        self.assertEqual(AUTHOR, "荆水龙泉")
        self.assertIn(AUTHOR, COPYRIGHT)
        self.assertIn("2026", COPYRIGHT)

    def test_app_package_exports_author(self):
        import app
        self.assertEqual(app.AUTHOR, AUTHOR)
        self.assertEqual(app.COPYRIGHT, COPYRIGHT)

    def test_single_definition(self):
        text = (ROOT / "app" / "version.py").read_text(encoding="utf-8")
        found = re.findall(r"^AUTHOR\s*=\s*['\"]([^'\"]+)['\"]",
                           text, re.MULTILINE)
        self.assertEqual(found, [AUTHOR])


class AuthorUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_about_shows_author_and_version(self):
        from app.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.close)
        text = w.about_text()
        self.assertIn(f"作者：{AUTHOR}", text)
        self.assertIn(APP_NAME, text)
        self.assertIn(version_tag(), text)
        self.assertEqual(w.windowTitle(), WINDOW_TITLE)


class AuthorPackagingTests(unittest.TestCase):
    def test_no_local_placeholder_left(self):
        for rel in selfcheck.AUTHOR_SCAN_FILES:
            with self.subTest(rel=rel):
                text = (ROOT / rel).read_text(encoding="utf-8-sig")
                self.assertNotIn('"local"', text)
                self.assertNotIn("'local'", text)

    def test_nsi_uses_author_macro(self):
        text = (ROOT / "tools" / "installer.nsi").read_text(encoding="utf-8-sig")
        self.assertIn("!ifndef AUTHOR", text)
        self.assertIn('"Publisher" "${AUTHOR}"', text)
        self.assertIn('"CompanyName" "${AUTHOR}"', text)
        self.assertIn('"LegalCopyright" "Copyright (C) 2026 ${AUTHOR}"', text)

    def test_installer_passes_author_to_nsis(self):
        text = (ROOT / "tools" / "make_installer.py").read_text(encoding="utf-8")
        self.assertIn('f"/DAUTHOR={AUTHOR}"', text)

    def test_license_page_injects_author(self):
        import make_installer
        staged = make_installer.normalize_license_text()
        body = staged.read_bytes().decode("utf-8-sig")
        self.assertIn(f"作者：{AUTHOR}", body)
        self.assertIn(f"版本：{version_tag()}", body)
        source = make_installer.LICENSE.read_text(encoding="utf-8-sig")
        self.assertNotIn(f"作者：{AUTHOR}", source)  # 源文本不写死

    def test_file_version_info_uses_author(self):
        import build
        text = build.write_version_info().read_text(encoding="utf-8")
        self.assertIn(f"StringStruct('CompanyName', '{AUTHOR}')", text)
        self.assertIn(f"StringStruct('LegalCopyright', '{COPYRIGHT}')", text)

    def test_real_project_is_consistent(self):
        self.assertEqual(selfcheck.current_author(), AUTHOR)
        self.assertEqual(selfcheck.author_consistency_problems(), [])


class AuthorConsistencyCheckTests(unittest.TestCase):
    def _fake_root(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "app" / "ui").mkdir(parents=True)
        (root / "tools" / "build").mkdir(parents=True)
        (root / "app" / "version.py").write_text(
            'AUTHOR = "荆水龙泉"\n', encoding="utf-8")
        (root / "app" / "main.py").write_text(
            "app.setOrganizationName(AUTHOR)\n", encoding="utf-8")
        (root / "app" / "ui" / "main_window.py").write_text(
            'f"作者：{AUTHOR}"\n', encoding="utf-8")
        (root / "tools" / "installer.nsi").write_text(
            '!ifndef AUTHOR\n"Publisher" "${AUTHOR}"\n'
            '"CompanyName" "${AUTHOR}"\n', encoding="utf-8")
        (root / "tools" / "license_page.txt").write_text("标题\n", encoding="utf-8")
        for rel in ("build.py", "tools/make_installer.py"):
            (root / rel).write_text("", encoding="utf-8")
        return root

    def test_clean_fake_root_passes(self):
        self.assertEqual(selfcheck.author_consistency_problems(self._fake_root()), [])

    def test_detects_local_placeholder(self):
        root = self._fake_root()
        (root / "app" / "main.py").write_text(
            'app.setOrganizationName("local")\n', encoding="utf-8")
        hits = " ".join(selfcheck.author_consistency_problems(root))
        self.assertIn("仍残留占位作者 local", hits)

    def test_detects_wrong_publisher_value(self):
        root = self._fake_root()
        nsi = root / "tools" / "installer.nsi"
        nsi.write_text(nsi.read_text(encoding="utf-8").replace(
            '"Publisher" "${AUTHOR}"', '"Publisher" "别的名字"'), encoding="utf-8")
        hits = " ".join(selfcheck.author_consistency_problems(root))
        self.assertIn("installer.nsi 缺少", hits)


if __name__ == "__main__":
    unittest.main()

"""编译 NSIS 单安装包（M4）。

用法：.venv/Scripts/python.exe tools/make_installer.py
前置：先跑 build.py 产出 dist/GroupPhotoAnnotator/；本机需有 makensis.exe
      （可放在 tools/nsis/makensis.exe，或已安装到系统 / PATH）。
产出：dist/合影点名_安装包_v<版本>.exe（版本取自 app/version.py）
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(ROOT))
from app.version import APP_NAME, AUTHOR, __version__, version_tag  # noqa: E402

APPFILES = ROOT / "dist" / "GroupPhotoAnnotator"
OUTFILE = ROOT / "dist" / f"{APP_NAME}_安装包_{version_tag()}.exe"
NSI = TOOLS / "installer.nsi"
ICON = ROOT / "assets" / "app_icon.ico"
# 许可页必须是干净纯文本、UTF-8 带 BOM、DOS 行尾；Markdown 清单不直接上许可页
LICENSE = TOOLS / "license_page.txt"
LICENSE_STAGED = TOOLS / "build" / "license_page.txt"
UTF8_BOM = b"\xef\xbb\xbf"

SYSTEM_NSIS = [
    Path("C:/Program Files (x86)/NSIS/makensis.exe"),
    Path("C:/Program Files/NSIS/makensis.exe"),
]


def find_makensis() -> Path | None:
    local = TOOLS / "nsis" / "makensis.exe"
    if not local.is_file():
        # 便携版解压后形如 tools/nsis/nsis-3.13/makensis.exe
        nested = sorted((TOOLS / "nsis").glob("*/makensis.exe"))
        if nested:
            local = nested[0]
    if local.is_file():
        return local
    for path in SYSTEM_NSIS:
        if path.is_file():
            return path
    found = shutil.which("makensis")
    return Path(found) if found else None


def normalize_license_text() -> Path:
    """生成 NSIS Unicode 安装程序能正确显示中文的许可页文本。

    NSIS 3 的 Unicode 安装程序读取 LicenseData 文本时，靠 BOM 识别 UTF-8；
    无 BOM 的 UTF-8 会被按系统 ANSI 代码页（简中为 GBK）解释成乱码。
    .txt 还必须是 DOS 行尾 CRLF，否则 RichEdit 会把整篇挤成一行。
    """
    if not LICENSE.is_file():
        raise FileNotFoundError(f"缺少许可页文本：{LICENSE}")
    raw = LICENSE.read_bytes()
    while raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM):]
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    # 版本号与作者由 app/version.py 注入，源文本不写死；先删旧行保证重复编译幂等
    lines = [ln for ln in text.split("\n")
             if not re.match(r"^(版本：v\d+\.\d+\.\d+|作者：.+)\s*$", ln)]
    lines.insert(1, f"版本：{version_tag()}")
    lines.insert(2, f"作者：{AUTHOR}")
    text = "\n".join(lines)
    if not text.endswith("\n"):
        text += "\n"
    LICENSE_STAGED.parent.mkdir(parents=True, exist_ok=True)
    LICENSE_STAGED.write_bytes(UTF8_BOM + text.replace("\n", "\r\n").encode("utf-8"))
    return LICENSE_STAGED


def main() -> int:
    if not APPFILES.is_dir():
        print("缺少单目录包：先运行 .venv/Scripts/python.exe build.py", file=sys.stderr)
        return 1
    makensis = find_makensis()
    if makensis is None:
        print("未找到 makensis.exe：请把 NSIS 便携版解压到 tools/nsis/，"
              "或安装 NSIS 3.x 后重试", file=sys.stderr)
        return 1

    # NSIS 按系统 ANSI 代码页解析脚本；转成带 BOM 的 UTF-8 才能正确读中文
    # 归一化 BOM：重复编译曾导致双 BOM（NSIS 报 Invalid command "??;"）
    raw = NSI.read_bytes()
    while raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM):]
    NSI.write_bytes(UTF8_BOM + raw)

    license_file = normalize_license_text()
    print("许可页文本：", license_file, flush=True)

    cmd = [
        str(makensis),
        "/V3",
        f"/DAPPFILES={APPFILES}",
        f"/DOUTFILE={OUTFILE}",
        f"/DLICENSEFILE={license_file}",
        f"/DAPPVERSION={__version__}",
        f"/DAUTHOR={AUTHOR}",
        f"/DAPPICON={ICON}",
        str(NSI),
    ]
    print("makensis:", makensis, flush=True)
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.stdout:
        print(result.stdout[-6000:])
    if result.stderr:
        print(result.stderr[-3000:], file=sys.stderr)
    if result.returncode != 0:
        print("NSIS 编译失败", file=sys.stderr)
        return result.returncode

    if not OUTFILE.is_file():
        print("未生成安装包", file=sys.stderr)
        return 1
    # 升版本后清掉 dist 里旧版本安装包（只匹配本产品同前缀的构建产物）
    pattern = re.compile(rf"^{re.escape(APP_NAME)}_安装包_v\d+\.\d+\.\d+\.exe$")
    for stale in OUTFILE.parent.glob(f"{APP_NAME}_安装包_v*.exe"):
        if stale != OUTFILE and pattern.match(stale.name):
            stale.unlink()
            print("已移除旧版本安装包：", stale.name)
    print(f"安装包：{OUTFILE}  {OUTFILE.stat().st_size / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""M4 打包合规自检：零联网 / 无特征向量 / 模型内置 / 许可清单 / 无字体分发。

用法：.venv/Scripts/python.exe tools/selfcheck.py
所有检查均为本地静态扫描与文件读取，不产生任何网络请求。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
DIST_APP = ROOT / "dist" / "GroupPhotoAnnotator"
MODEL_NAME = "face_detection_yunet_2023mar.onnx"
LICENSE_FILE = "THIRD_PARTY_LICENSES.md"
LICENSE_PAGE = ROOT / "tools" / "license_page.txt"
LICENSE_PAGE_STAGED = ROOT / "tools" / "build" / "license_page.txt"
UTF8_BOM = b"\xef\xbb\xbf"

# 业务代码里不允许出现的联网入口（注释/文档字符串里提到不算）
NETWORK_PATTERN = re.compile(
    r"^\s*(?:from|import)\s+(?:requests|urllib|socket|http\.client|httpx|aiohttp)"
    r"|\burlopen\s*\(|\bQNetworkAccessManager\b|\brequests\.(?:get|post|put|delete)"
    r"|\burllib\.request\b|\bsocket\.socket\s*\(|\bhttpx\.(?:get|post)",
    re.MULTILINE,
)
FEATURE_KEYS = ("embedding", "feature_vector", "descriptor", "facenet",
                "face_recognizer", "arcface")

# 版本号唯一来源：app/version.py。其余受控文件里出现 x.y.z 字面量即为硬编码。
VERSION_SOURCE = APP / "version.py"
VERSION_LITERAL = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?![\d.])")
# 许可页与第三方许可清单里写的是「第三方组件」的版本号，不属于本产品版本，
# 故意不纳入扫描；许可页的本产品版本由 make_installer.py 注入并单独校验。
VERSION_SCAN_FILES = (
    "app/__init__.py", "app/main.py", "app/ui/main_window.py",
    "run.py", "build.py", "build.spec",
    "tools/installer.nsi", "tools/make_installer.py",
    "tools/make_portable.py", "tools/selfcheck.py",
)


def current_version(root: Path = ROOT) -> str:
    """从 app/version.py 文本读取版本号（不 import，避免路径/缓存干扰）。"""
    text = (root / "app" / "version.py").read_text(encoding="utf-8")
    match = re.search(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
    if not match:
        raise ValueError("app/version.py 缺少 __version__ 定义")
    return match.group(1)


def version_consistency_problems(root: Path = ROOT) -> list[str]:
    """版本号单点定义、全局派生：界面 / 打包 / 许可页 / 文件版本资源一致。"""
    problems: list[str] = []
    try:
        version = current_version(root)
    except (OSError, ValueError) as exc:
        return [f"读取版本源失败：{exc}"]
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", version):
        problems.append(f"版本号不符合 SemVer：{version!r}")
    tag = "v" + version

    # 版本源自身只校验 __version__ 唯一且合法；docstring 里的升版示例不算硬编码
    source_text = (root / "app" / "version.py").read_text(encoding="utf-8")
    assignments = re.findall(r"^__version__\s*=\s*['\"]([^'\"]+)['\"]",
                             source_text, re.MULTILINE)
    if len(assignments) != 1 or assignments[0] != version:
        problems.append("app/version.py 中 __version__ 应且仅应定义一次")

    scan = list(VERSION_SCAN_FILES)
    scan += [p.name for p in sorted(root.glob("*.md"))
             if p.name != "THIRD_PARTY_LICENSES.md"]
    for rel in scan:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig")
        for hit in set(VERSION_LITERAL.findall(text)):
            problems.append(f"{rel} 硬编码版本号 {hit}，应从 app/version.py 派生")

    dist = root / "dist"
    for prefix, suffix in (("合影点名_安装包_", ".exe"), ("合影点名_便携版_", ".zip")):
        for p in sorted(dist.glob(prefix + "v*" + suffix)):
            if tag not in p.name:
                problems.append(f"交付物版本与版本源不符：{p.name}")

    staged = root / "tools" / "build" / "license_page.txt"
    source = root / "tools" / "license_page.txt"
    # 旧 staged 是上一轮编译产物（比源还旧）时视为待重编译，不误报
    if staged.is_file() and source.is_file() and \
            staged.stat().st_mtime >= source.stat().st_mtime:
        text = staged.read_bytes().decode("utf-8-sig")
        if f"版本：{tag}" not in text:
            problems.append("安装许可页缺少/版本不符的版本行")

    info = root / "tools" / "build" / "file_version_info.txt"
    if info.is_file():
        text = info.read_text(encoding="utf-8")
        if f"'ProductVersion', '{version}'" not in text or \
                f"filevers=({version.replace('.', ', ')}, 0)" not in text:
            problems.append("Windows 文件版本资源与版本源不符")
    return problems


def scan_sources() -> list[str]:
    """返回业务源码中命中联网关键字的行（应为空）。"""
    hits: list[str] = []
    for path in sorted([*APP.rglob("*.py"), ROOT / "run.py"]):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if NETWORK_PATTERN.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()}")
    return hits


def has_feature_fields(project_dir: Path) -> list[str]:
    """检查项目明文文件里是否出现特征向量类字段。"""
    path = project_dir / "project.json"
    if not path.is_file():
        return [f"缺少 {path}"]
    text = path.read_text(encoding="utf-8").lower()
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        return [f"project.json 不是合法 JSON: {exc}"]
    return [f"出现禁止字段 {key}" for key in FEATURE_KEYS if key in text]


def license_page_problems() -> list[str]:
    """NSIS 许可页乱码防护：源文本干净、编译用文本带 UTF-8 BOM 且纯 CRLF。"""
    problems: list[str] = []
    if not LICENSE_PAGE.is_file():
        return [f"缺少 {LICENSE_PAGE}"]
    src = LICENSE_PAGE.read_bytes()
    try:
        text = src.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return [f"许可页源文本非 UTF-8: {exc}"]
    for mark in ("|", "`", "# ", "---"):
        if mark in text:
            problems.append(f"许可页含 Markdown 标记 {mark!r}")
    if LICENSE_PAGE_STAGED.is_file():
        data = LICENSE_PAGE_STAGED.read_bytes()
        if not data.startswith(UTF8_BOM):
            problems.append("编译用许可页缺少 UTF-8 BOM（乱码根因）")
        body = data[len(UTF8_BOM):] if data.startswith(UTF8_BOM) else data
        if b"\n" in body.replace(b"\r\n", b"") or b"\r" in body.replace(b"\r\n", b""):
            problems.append("编译用许可页含非 CRLF 行尾")
    return problems


AUTHOR_SCAN_FILES = (
    "app/main.py", "build.py", "tools/installer.nsi", "tools/make_installer.py",
)


def current_author(root: Path = ROOT) -> str:
    """从 app/version.py 文本读取作者（不与版本混用）。"""
    text = (root / "app" / "version.py").read_text(encoding="utf-8")
    match = re.search(r"^AUTHOR\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
    if not match:
        raise ValueError("app/version.py 缺少 AUTHOR 定义")
    return match.group(1)


def author_consistency_problems(root: Path = ROOT) -> list[str]:
    """作者单一来源：界面 / 组织名 / 注册表 / 安装包版本资源 / 许可页一致。"""
    problems: list[str] = []
    try:
        author = current_author(root)
    except (OSError, ValueError) as exc:
        return [f"读取作者失败：{exc}"]
    source = (root / "app" / "version.py").read_text(encoding="utf-8")
    found = re.findall(r"^AUTHOR\s*=\s*['\"]([^'\"]+)['\"]", source, re.MULTILINE)
    if len(found) != 1 or found[0] != author:
        problems.append("app/version.py 中 AUTHOR 应且仅应定义一次")

    for rel in AUTHOR_SCAN_FILES:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig")
        if '"local"' in text or "'local'" in text:
            problems.append(f"{rel} 仍残留占位作者 local，应从 app/version.py 派生")

    nsi = (root / "tools" / "installer.nsi").read_text(encoding="utf-8-sig")
    for needed in ("!ifndef AUTHOR", '"Publisher" "${AUTHOR}"',
                   '"CompanyName" "${AUTHOR}"'):
        if needed not in nsi:
            problems.append(f"installer.nsi 缺少 {needed}")
    main_py = (root / "app" / "main.py").read_text(encoding="utf-8")
    if "setOrganizationName(AUTHOR)" not in main_py:
        problems.append("app/main.py 未用 AUTHOR 设置组织名")
    window = (root / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    if "作者：" not in window or "AUTHOR" not in window:
        problems.append("关于对话框未显示 AUTHOR")

    staged = root / "tools" / "build" / "license_page.txt"
    src = root / "tools" / "license_page.txt"
    if staged.is_file() and src.is_file() and \
            staged.stat().st_mtime >= src.stat().st_mtime:
        if f"作者：{author}" not in staged.read_bytes().decode("utf-8-sig"):
            problems.append("安装许可页缺少/作者不符的作者行")

    info = root / "tools" / "build" / "file_version_info.txt"
    if info.is_file() and f"StringStruct('CompanyName', '{author}')" not in \
            info.read_text(encoding="utf-8"):
        problems.append("Windows 文件版本资源 CompanyName 与 AUTHOR 不符")
    return problems


def dist_files() -> list[Path]:
    return [f for f in DIST_APP.rglob("*") if f.is_file()] if DIST_APP.exists() else []


def icon_problems(root: Path = ROOT) -> list[str]:
    """应用图标：矢量母版 + 多尺寸 ICO + 主程序与安装包均已接入。"""
    problems: list[str] = []
    svg = root / "assets" / "app_icon.svg"
    ico = root / "assets" / "app_icon.ico"
    if not svg.is_file():
        problems.append("缺少矢量母版 assets/app_icon.svg")
    if not ico.is_file():
        problems.append("缺少多尺寸图标 assets/app_icon.ico")
    else:
        try:
            from PIL import Image
            with Image.open(ico) as image:
                sizes = set(image.info.get("sizes") or [])
            needed = {(16, 16), (32, 32), (48, 48), (256, 256)}
            if not needed.issubset(sizes):
                problems.append(f"ICO 尺寸不全：{sorted(sizes)}")
        except Exception as exc:
            problems.append(f"ICO 无法解析：{exc}")
    spec = root / "build.spec"
    text = spec.read_text(encoding="utf-8") if spec.is_file() else ""
    if "icon=ICON" not in text or "assets/app_icon.ico" not in text:
        problems.append("build.spec 未接入 exe 图标 app_icon.ico")
    if "('assets/app_icon.ico', 'assets')" not in text:
        problems.append("build.spec 未将 ICO 打进运行时资源（窗口标题栏图标）")
    main_py = (root / "app" / "main.py").read_text(encoding="utf-8") \
        if (root / "app" / "main.py").is_file() else ""
    if "setWindowIcon(window_icon())" not in main_py:
        problems.append("app/main.py 未设置 Qt 窗口图标")
    nsi = (root / "tools" / "installer.nsi").read_text(encoding="utf-8-sig")
    for needed in ("!ifndef APPICON", '!define MUI_ICON "${APPICON}"',
                   '!define MUI_UNICON "${APPICON}"', 'Icon "${APPICON}"',
                   'UninstallIcon "${APPICON}"'):
        if needed not in nsi:
            problems.append(f"installer.nsi 缺少 {needed}")
    # 省略 CreateShortCut 的图标参数会把 $INSTDIR 目录写成图标源，桌面显示默认文件夹图标
    for line in nsi.splitlines():
        if line.strip().startswith("CreateShortCut") and "${APPNAME}.lnk" in line:
            if '"$INSTDIR\\GroupPhotoAnnotator.exe" 0' not in line:
                problems.append("快捷方式未显式指定 exe 图标：" + line.strip())
    maker = (root / "tools" / "make_installer.py").read_text(encoding="utf-8")
    if "/DAPPICON=" not in maker:
        problems.append("make_installer.py 未传 /DAPPICON")
    return problems


def dir_size_mb(paths: list[Path]) -> float:
    return sum(p.stat().st_size for p in paths) / 1024 / 1024


def run() -> int:
    checks: list[tuple[str, bool, str]] = []

    def record(label: str, ok: bool, detail: str = "") -> None:
        checks.append((label, bool(ok), detail))

    net_hits = scan_sources()
    record("业务源码零联网调用", not net_hits,
           f"{len(net_hits)} 处命中" if net_hits else "app/ 与 run.py 全量扫描无命中")

    ver_problems = version_consistency_problems()
    record("版本号单一来源且全局一致", not ver_problems,
           "；".join(ver_problems) or f"v{current_version()}：界面/安装包/便携版/许可页/文件版本资源同源")

    author_problems = author_consistency_problems()
    record("作者信息单一来源且全局一致", not author_problems,
           "；".join(author_problems) or
           f"{current_author()}：关于/组织名/注册表 Publisher/版本资源/许可页同源")

    record("YuNet 模型随源码内置", (ROOT / "assets" / MODEL_NAME).is_file(),
           f"assets/{MODEL_NAME}")
    example_src = ROOT / "assets" / "example"
    spec_text = (ROOT / "build.spec").read_text(encoding="utf-8")
    example_ok = (
        (example_src / "示例_小学毕业照.png").is_file()
        and (example_src / "project.json").is_file()
        and "('assets/example', 'assets/example')" in spec_text
    )
    record("内置示例资源存在且已接入打包", example_ok,
           "assets/example/（毕业照 + 37 人预标注名单）→ _internal/assets/example")
    record("第三方许可清单存在", (ROOT / LICENSE_FILE).is_file(), LICENSE_FILE)
    icon_issues = icon_problems()
    record("应用图标多尺寸且已接入主程序与安装包", not icon_issues,
           "；".join(icon_issues) or "SVG 母版 + 16–256px ICO + exe/NSIS 同源")
    lic_problems = license_page_problems()
    record("安装许可页编码合规（UTF-8 BOM / CRLF / 纯文本）",
           not lic_problems, "；".join(lic_problems) or "源文本干净，编译用文本带 BOM 且纯 CRLF")

    demo = ROOT / "_demo" / "2026年会示例"
    demo_issues = has_feature_fields(demo) if demo.exists() else ["示例项目不存在（跳过）"]
    record("project.json 明文且无特征向量字段",
           not demo_issues or demo_issues == ["示例项目不存在（跳过）"],
           "；".join(demo_issues))

    files = dist_files()
    if files:
        record("单目录包内含主程序",
               (DIST_APP / "GroupPhotoAnnotator.exe").is_file(),
               "GroupPhotoAnnotator.exe")
        record("单目录包内含 YuNet 模型",
               any(p.name == MODEL_NAME for p in files), MODEL_NAME)
        ex_dir = DIST_APP / "_internal" / "assets" / "example"
        record("单目录包内含内置示例",
               (ex_dir / "示例_小学毕业照.png").is_file()
               and (ex_dir / "project.json").is_file(),
               "_internal/assets/example")
        record("单目录包内含许可清单",
               any(p.name == LICENSE_FILE for p in files), LICENSE_FILE)
        fonts = [p for p in files if p.suffix.lower() in (".ttf", ".ttc", ".otf")]
        record("不随包分发字体", not fonts,
               f"{len(fonts)} 个字体文件" if fonts else "0 个字体文件（用系统字体）")
        record("单目录包体积在方案预估区间（<=300MB）",
               dir_size_mb(files) <= 300, f"{dir_size_mb(files):.1f} MB")
        print(f"  单目录包：{len(files)} 个文件，{dir_size_mb(files):.1f} MB")
    else:
        record("单目录包已构建", False, "dist/GroupPhotoAnnotator/ 不存在（需先跑 build.py）")

    print("\n==== M4 合规自检 ====")
    for label, ok, detail in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))
    failed = [label for label, ok, _ in checks if not ok]
    print(f"\n结果：{len(checks) - len(failed)}/{len(checks)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run())

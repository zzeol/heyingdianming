"""一键构建单目录可执行包（M4）。

用法：.venv/Scripts/python.exe build.py
产出：dist/GroupPhotoAnnotator/（单目录，供 NSIS 打成单个安装包）
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
APP_DIR = DIST / "GroupPhotoAnnotator"
EXE = APP_DIR / "GroupPhotoAnnotator.exe"
MODEL_NAME = "face_detection_yunet_2023mar.onnx"


def dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


VERSION_INFO = ROOT / "tools" / "build" / "file_version_info.txt"


def write_version_info() -> Path:
    """由 app/version.py 生成 PyInstaller 的 Windows 文件版本资源文本。

    这样 exe 的「属性 → 详细信息」里能看到与界面一致的版本号，
    且版本号仍然只有 app/version.py 一个来源。
    """
    from app.version import (APP_NAME, AUTHOR, COPYRIGHT, __version__,
                             file_version, file_version_tuple)

    VERSION_INFO.parent.mkdir(parents=True, exist_ok=True)
    text = f"""# -*- coding: utf-8 -*-
# 由 build.py 从 app/version.py 生成，勿手工修改
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={file_version_tuple()},
    prodvers={file_version_tuple()},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
    ),
  kids=[
    StringFileInfo([
      StringTable('080404b0', [
        StringStruct('CompanyName', '{AUTHOR}'),
        StringStruct('FileDescription', '{APP_NAME}'),
        StringStruct('FileVersion', '{file_version()}'),
        StringStruct('InternalName', 'GroupPhotoAnnotator'),
        StringStruct('LegalCopyright', '{COPYRIGHT}'),
        StringStruct('ProductName', '{APP_NAME}'),
        StringStruct('ProductVersion', '{__version__}')
        ])
      ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
    ]
  )
"""
    VERSION_INFO.write_text(text, encoding="utf-8")
    return VERSION_INFO


def clean_stale_large_files() -> None:
    """只精确移除被 spec 排除、但上一轮构建遗留下来的两个大文件。

    不整目录删除（构建产物可再生，但环境对批量删除有保护），
    PyInstaller --noconfirm 会覆盖其余同名输出；复用 build/ 缓存还能加速。
    """
    stale = [
        APP_DIR / "_internal" / "cv2" / "opencv_videoio_ffmpeg510_64.dll",
        APP_DIR / "_internal" / "PIL" / "_avif.cp313-win_amd64.pyd",
    ]
    for path in stale:
        if path.is_file():
            path.unlink()
            print(f"  清理旧产物：{path.relative_to(APP_DIR)}")


def main() -> int:
    clean_stale_large_files()
    print("文件版本资源：", write_version_info(), flush=True)
    # 构建到全新目录：PyInstaller --noconfirm 会删除已有输出目录，
    # 而环境对批量删除有保护，故绝不让它覆盖 dist/GroupPhotoAnnotator。
    stamp = str(int(time.time()))
    staging = DIST / f"_staging_{stamp}"
    DIST.mkdir(exist_ok=True)
    cmd = [sys.executable, "-m", "PyInstaller", "build.spec",
           "--noconfirm", "--distpath", str(staging), "--workpath", str(BUILD)]
    print("构建命令：", " ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        print("PyInstaller 构建失败", file=sys.stderr)
        return result.returncode

    built = staging / "GroupPhotoAnnotator"
    if not built.is_dir():
        print("未找到构建产物", file=sys.stderr)
        return 1
    if APP_DIR.exists():
        # 同盘改名移出，不删除任何文件；旧产物放在工作区根供需要时回收
        moved = ROOT.parent / f"_old_build_{stamp}"
        APP_DIR.rename(moved)
        print(f"旧产物已移至：{moved}（可手动删除）")
    built.rename(APP_DIR)
    staging.rmdir()

    checks = {
        "主程序": EXE,
        "内置 YuNet 模型（_internal/assets）": APP_DIR / "_internal" / "assets" / MODEL_NAME,
        # PyInstaller 6.x 把所有 datas（含 dest='.'）统一收进 _internal/
        "第三方许可清单": APP_DIR / "_internal" / "THIRD_PARTY_LICENSES.md",
    }
    ok = True
    for label, path in checks.items():
        exists = path.is_file()
        print(f"  [{'OK' if exists else '缺失'}] {label}: {path}")
        ok &= exists

    if APP_DIR.exists():
        files = [f for f in APP_DIR.rglob("*") if f.is_file()]
        size_mb = dir_size(APP_DIR) / 1024 / 1024
        print(f"\n单目录包：{len(files)} 个文件，{size_mb:.1f} MB")
        largest = sorted(files, key=lambda f: f.stat().st_size, reverse=True)[:8]
        for f in largest:
            print(f"  {f.stat().st_size / 1024 / 1024:7.1f} MB  {f.relative_to(APP_DIR)}")
    print("\n构建结果：", "通过" if ok else "存在缺失项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

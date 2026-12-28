"""生成便携版 zip（NSIS 安装包之外的备用分发方式）。

用法：.venv/Scripts/python.exe tools/make_portable.py
产出：dist/合影点名_便携版_v<版本>.zip（版本取自 app/version.py）
解压后直接双击 合影点名/GroupPhotoAnnotator.exe，无需安装、无需 Python。
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.version import APP_NAME, version_tag  # noqa: E402

SRC = ROOT / "dist" / "GroupPhotoAnnotator"
OUT = ROOT / "dist" / f"{APP_NAME}_便携版_{version_tag()}.zip"
TOP = APP_NAME


def main() -> int:
    if not SRC.is_dir():
        print("缺少单目录包：先运行 build.py")
        return 1
    files = [f for f in SRC.rglob("*") if f.is_file()]
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in files:
            zf.write(f, Path(TOP) / f.relative_to(SRC))
    print(f"便携版：{OUT}  {OUT.stat().st_size / 1024 / 1024:.1f} MB "
          f"（{len(files)} 个文件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

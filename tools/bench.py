"""M4 纯 CPU 性能实测：合成 80 人级合影，测「检测 → 渲染 → 导出」全链路。

用法：.venv/Scripts/python.exe tools/bench.py
不联网、不依赖示例项目、不改用户数据（全部在系统临时目录里完成）。
验收线：单张 80 人合影几十秒内（< 60s）。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app.core.detect import FaceDetector, detect_logged  # noqa: E402
from app.core.export import export_project  # noqa: E402
from app.core.project import Project  # noqa: E402
from app.core.roster import parse_roster  # noqa: E402

TILE = 300                  # 单张人脸 tile 边长（示例合影为 4×3 个 300×300 拼块）
COLS, ROWS = 10, 8          # 80 张脸 → 3000×2400
LIMIT_SECONDS = 60.0
MIN_DETECTED = 40           # 检出率下限，防止「0 个框也算通过」的假阳性


def make_group_photo(path: Path) -> None:
    """平铺单张人脸拼块，合成 80 人级大合影（脸保持正常像素尺寸）。"""
    src = ROOT / "_demo" / "示例合影.jpg"
    img = cv2.imdecode(np.fromfile(str(src), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("缺少示例合影，无法合成性能用例")
    tile = img[0:TILE, 0:TILE].copy()
    canvas = np.tile(tile, (ROWS, COLS, 1))
    ok, buf = cv2.imencode(".jpg", canvas,
                           [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        raise RuntimeError("合成图片失败")
    path.write_bytes(buf.tobytes())


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="gpa_bench_"))
    try:
        photo = tmp / "80人合影.jpg"
        make_group_photo(photo)
        h, w = cv2.imdecode(np.fromfile(str(photo), dtype=np.uint8),
                            cv2.IMREAD_COLOR).shape[:2]
        print(f"合成合影：{w}×{h}，{COLS}×{ROWS} = {COLS * ROWS} 张脸")

        root = tmp / "性能实测"
        names = "\n".join(f"参会{i + 1:02d}" for i in range(80))
        project = Project.create(root, "性能实测", [str(photo)],
                                 parse_roster(names))

        t0 = time.perf_counter()
        detector = FaceDetector()
        t_init = time.perf_counter() - t0

        t0 = time.perf_counter()
        boxes = detect_logged(detector, project.image_path(project.photos[0]))
        t_detect = time.perf_counter() - t0
        project.photos[0].boxes = boxes
        for i, box in enumerate(boxes[: len(boxes) // 2]):
            box.name_id = project.roster[i].id if i < len(project.roster) else None
        project.save()

        t0 = time.perf_counter()
        report = export_project(project, csv_checklist=True)
        t_export = time.perf_counter() - t0

        total = t_init + t_detect + t_export
        print(f"  模型加载      {t_init:6.2f}s")
        print(f"  检测出框      {t_detect:6.2f}s  → {len(boxes)} 个框")
        print(f"  渲染 + 导出   {t_export:6.2f}s  → {len(report.image_paths)} 张标注图"
              f" + {'1 份 CSV' if report.csv_path else '无 CSV'}")
        print(f"  合计          {total:6.2f}s（验收线 {LIMIT_SECONDS:.0f}s）")
        print(f"  检出率        {len(boxes) / (COLS * ROWS) * 100:.0f}%")
        ok = total < LIMIT_SECONDS and len(boxes) >= MIN_DETECTED
        print("结论：", "通过（单张 80 人合影几十秒内）" if ok else
              f"未达标（耗时或检出数不足 {MIN_DETECTED}）")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())

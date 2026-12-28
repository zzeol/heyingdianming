"""生成内置示例项目数据（小学毕业照：37 张人脸 + 演示名单 + 全部标注）。

示例图片放在 assets/example/示例_小学毕业照.png；本脚本用内置 YuNet 检测并
按「从上到下、每排从左到右」排序，给每位人物分配演示姓名（学生01…、
老师01…），产出 assets/example/project.json。

演示姓名不是真实姓名，仅用于展示标注效果；用户可在软件里自由改名/删除。
运行：.venv/Scripts/python.exe tools/make_example.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.detect import FaceDetector
from app.core.project import PROJECT_FILE

EXAMPLE_DIR = ROOT / "assets" / "example"
IMAGE_NAME = "示例_小学毕业照.png"
ACTIVITY_NAME = "小学毕业照（示例）"


def ordered_boxes(image_path: Path) -> list[list[dict]]:
    """按三排分组、每排从左到右排序，返回 3 组框字典。"""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8),
                       cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"无法读取示例图片：{image_path}")
    height, width = img.shape[:2]
    boxes = FaceDetector().detect(image_path)
    rows: list[list[dict]] = [[], [], []]
    for box in boxes:
        # 用框上沿 y 分排（后排站得高、中排次之、前排坐姿最低）
        y_ratio = box["y"] / height
        row = 0 if y_ratio <= 0.45 else (1 if y_ratio <= 0.54 else 2)
        rows[row].append(box)
    for row in rows:
        row.sort(key=lambda b: b["x"])
    return rows


def build_project() -> dict:
    image = EXAMPLE_DIR / IMAGE_NAME
    rows = ordered_boxes(image)
    # 这张示例照片前排中间三位是老师，其余为学生
    teacher_slots = {5, 6, 7}
    names: list[str] = []
    student_no = 0
    for row_index, row in enumerate(rows):
        for col_index, _ in enumerate(row):
            if row_index == 2 and col_index in teacher_slots:
                names.append(f"老师{len([n for n in names if n.startswith('老师')]) + 1:02d}")
            else:
                student_no += 1
                names.append(f"学生{student_no:02d}")

    flat = [box for row in rows for box in row]
    if len(flat) != len(names):
        raise RuntimeError(f"框数与名单数不一致：{len(flat)} vs {len(names)}")

    roster = []
    boxes = []
    roster_ids = []
    for index, (box, name) in enumerate(zip(flat, names), start=1):
        person_id = f"n_ex_{index:02d}"
        roster.append({"id": person_id, "name": name, "note": ""})
        boxes.append({
            "id": f"b_ex_{index:02d}",
            "x": box["x"], "y": box["y"], "w": box["w"], "h": box["h"],
            "name_id": person_id,
        })
        roster_ids.append(person_id)
    return {
        "version": 1,
        "activity_name": ACTIVITY_NAME,
        "roster": roster,
        "photos": [{
            "file": f"photos/{IMAGE_NAME}",
            "boxes": boxes,
            "roster_ids": roster_ids,
        }],
        "export_settings": {"csv_checklist": False},
    }


def main() -> None:
    data = build_project()
    target = EXAMPLE_DIR / PROJECT_FILE
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(f"内置示例：{len(data['roster'])} 人 / {len(data['photos'][0]['boxes'])} 框 -> {target}")


if __name__ == "__main__":
    main()

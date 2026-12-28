"""内置示例：小学毕业照 + 预生成的演示名单与 37 处姓名标注。

用途：
- 首次启动 / 无项目时自动打开示例，让用户一进来就看到标注效果；
- 用户点「选择文件夹」时，若所选文件夹为空（没有照片、没有 project.json），
  自动把示例照片与标注写入该文件夹，方便直接试标注、改名、导出；
- 若所选文件夹（或后续导入的照片）中**已包含同一张小学毕业照**，按图片内容
  （MD5）识别后自动套用 37 人名单与 37 处标注，不额外复制照片、不覆盖已有标注；
- 其余已有照片与项目数据绝不写入示例，避免污染真实合影。

示例资源随包内置于 assets/example/，照片与示例姓名均为演示数据，
姓名可随时在名单面板改名/删除；不联网、不读取桌面原图。
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from functools import lru_cache
from pathlib import Path

from .detect import bundle_roots
from .project import PROJECT_FILE, SUPPORTED_IMAGES, Box, Project, new_id
from .roster import Person

EXAMPLE_DIR_NAME = "example"
EXAMPLE_IMAGE_NAME = "示例_小学毕业照.png"
LEGACY_IMAGE_NAME = "小学毕业照.png"  # 旧版内置示例文件名，仅用于迁移清理
EXAMPLE_FOLDER_NAME = "合影点名_内置示例"


def example_asset_dir() -> Path:
    """定位随包内置示例目录（兼容源码、冻结版 _MEIPASS 与 exe 同级）。"""
    for root in bundle_roots():
        candidate = root / "assets" / EXAMPLE_DIR_NAME
        if (candidate / PROJECT_FILE).is_file() and (candidate / EXAMPLE_IMAGE_NAME).is_file():
            return candidate
    raise FileNotFoundError(
        "未找到内置示例资源 assets/example/"
    )


def example_data() -> tuple[dict, bytes]:
    """返回 (project.json 内容, 示例图片字节)，一次读取，离线可用。"""
    folder = example_asset_dir()
    data = json.loads((folder / PROJECT_FILE).read_text(encoding="utf-8"))
    image = (folder / EXAMPLE_IMAGE_NAME).read_bytes()
    return data, image


def example_home() -> Path:
    """软件专用示例工作目录，与用户照片目录、安装目录分开。"""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / EXAMPLE_FOLDER_NAME


def is_seedable_folder(root: str | Path) -> bool:
    """只有「空文件夹 / 仅有无关非图片文件」才允许自动写入示例。"""
    root = Path(root)
    if not root.is_dir():
        return False
    if (root / PROJECT_FILE).is_file():
        return False
    for name in ("photos", "logs"):
        sub = root / name
        if sub.is_dir() and any(sub.iterdir()):
            return False
    for entry in root.iterdir():
        if entry.is_file() and entry.suffix.lower() in SUPPORTED_IMAGES:
            return False
    return True


def seed_example(root: str | Path) -> Project | None:
    """向空文件夹写入内置示例（照片副本 + 名单 + 37 处标注）。

    文件夹已有照片或项目数据时返回 None，不改动任何已有文件。
    """
    root = Path(root)
    if not is_seedable_folder(root):
        return None
    data, image = example_data()
    # 用户选中的文件夹就是活动文件夹：活动名沿用一步流程规则（取文件夹名）
    data["activity_name"] = root.name or data["activity_name"]
    (root / "photos").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    image_path = root / "photos" / EXAMPLE_IMAGE_NAME
    image_path.write_bytes(image)
    (root / PROJECT_FILE).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return Project.load(root)


@lru_cache(maxsize=1)
def example_image_hash() -> str:
    """内置示例图片的 MD5，用于识别用户文件夹中的同一张毕业照。"""
    return hashlib.md5(example_data()[1]).hexdigest()


def is_example_image(path: str | Path) -> bool:
    """按文件内容（大小 + MD5）判断是否为内置示例那张小学毕业照。"""
    target = Path(path)
    if not target.is_file():
        return False
    master = example_asset_dir() / EXAMPLE_IMAGE_NAME
    if target.stat().st_size != master.stat().st_size:
        return False
    return hashlib.md5(target.read_bytes()).hexdigest() == example_image_hash()


def apply_example_annotations(project: Project, photo_index: int) -> int:
    """给项目中的示例毕业照自动套用 37 人名单与 37 处标注。

    仅当该照片尚未有任何框与名单时执行，绝不覆盖用户已做的标注；
    每张照片使用独立的 Person / Box id，避免与项目已有数据冲突。
    返回套用的人员数（0 表示未套用）。
    """
    photo = project.photos[photo_index]
    if photo.boxes or photo.roster_ids:
        return 0
    if not is_example_image(project.image_path(photo)):
        return 0
    data, _ = example_data()
    sample = data["photos"][0]
    id_map: dict[str, str] = {}
    for person in data["roster"]:
        clone = Person(new_id("n"), person["name"], person.get("note", ""))
        project.roster.append(clone)
        id_map[person["id"]] = clone.id
    photo.boxes = [Box(new_id("b"), box["x"], box["y"], box["w"], box["h"],
                       id_map[box["name_id"]]) for box in sample["boxes"]]
    photo.roster_ids = [id_map[pid] for pid in sample["roster_ids"]]
    return len(photo.roster_ids)


def apply_example_to_matching_photos(project: Project) -> int:
    """遍历项目照片，为所有与内置示例同内容的照片套用标注，返回套用张数。"""
    applied = 0
    for index in range(len(project.photos)):
        if apply_example_annotations(project, index):
            applied += 1
    return applied


def ensure_example_project() -> Project:
    """保证专用示例工作目录存在且内容完整，返回可编辑的示例项目。"""
    home = example_home()
    data, image = example_data()
    image_path = home / "photos" / EXAMPLE_IMAGE_NAME
    project_path = home / PROJECT_FILE
    stale_ref = (project_path.is_file()
                 and f"photos/{EXAMPLE_IMAGE_NAME}" not in
                 project_path.read_text(encoding="utf-8"))
    if (not image_path.is_file() or image_path.stat().st_size != len(image)
            or not project_path.is_file() or stale_ref):
        home.mkdir(parents=True, exist_ok=True)
        (home / "photos").mkdir(parents=True, exist_ok=True)
        (home / "logs").mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(image)
        project_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # 旧版示例工作目录里残留的旧文件名副本：确认内容确为内置示例后才清理
    legacy = home / "photos" / LEGACY_IMAGE_NAME
    if legacy.is_file() and is_example_image(legacy):
        legacy.unlink()
    return Project.load(home)

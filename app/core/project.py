"""活动项目：创建、续标、明文保存、清除标注数据。

一步流程：用户选中的「合影文件夹」本身就是项目文件夹，不再另建子文件夹、
也不再要求输入活动名称（默认取文件夹名）。文件夹结构：
    合影文件夹/
      原始照片.jpg      用户原有文件，软件只读不删
      project.json      明文：框坐标 + 姓名映射 + 名单 + 原图相对路径
      photos/           原图副本（软件生成）
      logs/app.log      纯文本运行日志（不含照片与姓名）
      导出结果/         导出图与 CSV（软件生成）

明确不存任何人脸特征向量 / 生物特征数据。
"""
from __future__ import annotations

import json
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .log import detach_project_log, get_logger
from .roster import Person

PROJECT_FILE = "project.json"
SUPPORTED_IMAGES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
# 软件自己写入的内容，清除标注数据时只动这些；与 render.EXPORT_DIR_NAME 保持一致。
PROJECT_OWNED = (PROJECT_FILE, "project.json.tmp", "photos", "logs", "导出结果")
# 与项目保留目录重名且非空时，就地新建会混淆用户已有文件，直接拒绝。
RESERVED_SUBDIRS = ("photos", "logs")


def new_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


@dataclass
class Box:
    id: str
    x: int
    y: int
    w: int
    h: int
    name_id: str | None = None

    def to_dict(self) -> dict:
        return {"id": self.id, "x": self.x, "y": self.y, "w": self.w,
                "h": self.h, "name_id": self.name_id}

    @classmethod
    def from_dict(cls, data: dict) -> "Box":
        return cls(data["id"], data["x"], data["y"], data["w"], data["h"],
                   data.get("name_id"))


@dataclass
class Photo:
    file: str
    boxes: list[Box] = field(default_factory=list)
    # 每张照片一份单独名单：按顺序列出本照片可用的人员 id。
    # None = 旧格式 / 内存构造的兼容模式（共享全池），load 旧项目时会自动拆分。
    roster_ids: list[str] | None = None

    def to_dict(self) -> dict:
        data = {"file": self.file, "boxes": [box.to_dict() for box in self.boxes]}
        if self.roster_ids is not None:
            data["roster_ids"] = list(self.roster_ids)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Photo":
        return cls(data["file"],
                   [Box.from_dict(item) for item in data.get("boxes", [])],
                   data.get("roster_ids"))


class Project:
    def __init__(self, root: Path, activity_name: str,
                 roster: list[Person] | None = None,
                 photos: list[Photo] | None = None,
                 export_settings: dict | None = None,
                 version: int = 1):
        self.root = Path(root)
        self.activity_name = activity_name
        self.roster = roster or []
        self.photos = photos or []
        self.export_settings = export_settings or {"csv_checklist": False}
        self.version = version

    # ---------- 创建 / 加载 / 保存 ----------

    @classmethod
    def create(cls, root: str | Path, activity_name: str,
               image_paths: list[str] | tuple[str, ...] = (),
               roster: list[Person] | tuple[Person, ...] = ()) -> "Project":
        root = Path(root)
        (root / "photos").mkdir(parents=True, exist_ok=True)
        (root / "logs").mkdir(parents=True, exist_ok=True)
        project = cls(root, activity_name, roster=list(roster))
        if image_paths:
            project.add_photos(image_paths)
        project.save()
        return project

    @classmethod
    def open_or_create(cls, root: str | Path) -> tuple["Project", bool]:
        """一步流程：选中的文件夹有 project.json 就续标，否则就地新建。

        就地新建时自动导入文件夹**顶层**的合影图片（子目录一律不扫，
        天然排除 photos/、logs/、导出结果/），活动名默认取文件夹名。
        返回 ``(project, created)``；created 表示本次是新建而非续标。
        """
        root = Path(root)
        if (root / PROJECT_FILE).is_file():
            return cls.load(root), False
        if not root.is_dir():
            raise FileNotFoundError(f"文件夹不存在：{root}")
        for name in RESERVED_SUBDIRS:
            sub = root / name
            if sub.is_dir() and any(sub.iterdir()):
                raise ValueError(
                    f"该文件夹内已有非空的 {name}/ 目录，为避免与已有文件混淆，请改选文件夹")
        images = sorted(
            (p for p in root.iterdir()
             if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGES),
            key=lambda p: p.name,
        )
        return cls.create(root, root.name or "未命名活动",
                          [str(p) for p in images]), True

    @classmethod
    def load(cls, root: str | Path) -> "Project":
        root = Path(root)
        path = root / PROJECT_FILE
        if not path.is_file():
            raise FileNotFoundError(f"不是有效的活动项目（缺少 {PROJECT_FILE}）：{root}")
        data = json.loads(path.read_text(encoding="utf-8"))
        project = cls(
            root=root,
            activity_name=data.get("activity_name", "未命名活动"),
            roster=[Person.from_dict(item) for item in data.get("roster", [])],
            photos=[Photo.from_dict(item) for item in data.get("photos", [])],
            export_settings=data.get("export_settings", {"csv_checklist": False}),
            version=data.get("version", 1),
        )
        project.migrate_legacy_roster()
        return project

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "activity_name": self.activity_name,
            "roster": [person.to_dict() for person in self.roster],
            "photos": [photo.to_dict() for photo in self.photos],
            "export_settings": self.export_settings,
        }

    def save(self) -> Path:
        path = self.root / PROJECT_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                        encoding="utf-8")
        temp.replace(path)
        return path

    # ---------- 内容操作 ----------

    def add_photos(self, image_paths: list[str] | tuple[str, ...]) -> int:
        added = 0
        for source in image_paths:
            src = Path(source)
            if not src.is_file() or src.suffix.lower() not in SUPPORTED_IMAGES:
                continue
            dest = self.root / "photos" / src.name
            index = 2
            while dest.exists():
                dest = self.root / "photos" / f"{src.stem}_{index}{src.suffix}"
                index += 1
            shutil.copy2(src, dest)
            self.photos.append(Photo(file=f"photos/{dest.name}"))
            added += 1
        get_logger().info("导入照片 %d 张", added)
        return added

    # ---------- 每张照片一份单独的名单 ----------

    def photo_roster_ids(self, photo_index: int) -> list[str]:
        """本张照片的名单 id 顺序；None 表示兼容模式（共享全池）。"""
        ids = self.photos[photo_index].roster_ids
        return [person.id for person in self.roster] if ids is None else list(ids)

    def photo_roster(self, photo_index: int) -> list[Person]:
        lookup = {person.id: person for person in self.roster}
        return [lookup[pid] for pid in self.photo_roster_ids(photo_index)
                if pid in lookup]

    def roster_for(self, photo: Photo) -> list[Person]:
        """按照片对象取名单（导出/渲染用，避免依赖下标）。"""
        try:
            return self.photo_roster(self.photos.index(photo))
        except ValueError:
            return list(self.roster)

    def photo_index_of_person(self, person_id: str) -> int | None:
        for index, photo in enumerate(self.photos):
            if person_id in (photo.roster_ids or []):
                return index
        return 0 if self.photos and any(
            p.roster_ids is None for p in self.photos) else None

    def migrate_legacy_roster(self) -> None:
        """旧项目（共享一份名单）打开时拆成每张照片各一份，幂等且无损。

        - 按各照片框的 name_id 归属；同一人被多张照片引用时复制成独立 Person，
          两份名单此后改名/删除互不影响。
        - 未被任何照片引用的人归到第一张照片，之后可用「删除」清理。
        """
        if any(photo.roster_ids is not None for photo in self.photos):
            return  # 已是独立名单格式
        if not self.photos:
            return
        lookup = {person.id: person for person in self.roster}
        per_photo: list[list[str]] = []
        seen: set[str] = set()
        for photo in self.photos:
            ids: list[str] = []
            local: set[str] = set()
            for box in photo.boxes:
                pid = box.name_id
                if not pid or pid not in lookup:
                    continue
                if pid in seen:
                    original = lookup[pid]
                    clone = Person(new_id("n"), original.name, original.note)
                    self.roster.append(clone)
                    lookup[clone.id] = clone
                    pid = clone.id
                    box.name_id = pid
                if pid not in local:
                    local.add(pid)
                    ids.append(pid)
            seen.update(local)
            per_photo.append(ids)
        assigned = set().union(*[set(ids) for ids in per_photo])
        per_photo[0].extend(person.id for person in self.roster
                            if person.id not in assigned)
        for photo, ids in zip(self.photos, per_photo):
            photo.roster_ids = ids

    def unique_person_name(self, name: str, exclude_id: str | None = None,
                           photo_index: int | None = None) -> str:
        """清洗姓名并避开同名；同名按既有约定自动加 (2)、(3) 编号。

        photo_index 给定时只在该张照片的名单内查重（名单彼此独立）。
        """
        cleaned = " ".join(str(name).strip().split())
        if not cleaned:
            raise ValueError("姓名不能为空")
        pool = (self.photo_roster(photo_index) if photo_index is not None
                else self.roster)
        existing = {person.name for person in pool
                    if person.id != exclude_id}
        index = 2
        final = cleaned
        while final in existing:
            final = f"{cleaned}({index})"
            index += 1
        return final

    def add_person_to_photo(self, photo_index: int, name: str,
                            note: str = "") -> Person:
        """临时新增：只进本张照片的名单。"""
        final = self.unique_person_name(name, photo_index=photo_index)
        person = Person(id=new_id("n"), name=final, note=note)
        self.roster.append(person)
        ids = self.photo_roster_ids(photo_index)
        ids.append(person.id)
        self.photos[photo_index].roster_ids = ids
        return person

    def merge_roster_to_photo(self, photo_index: int,
                              people: list[Person]) -> int:
        """导入名单只作用于当前照片；按本张照片名单去重。"""
        existing = {person.name for person in self.photo_roster(photo_index)}
        added = 0
        for person in people:
            name = " ".join(person.name.strip().split())
            if not name or name in existing:
                continue
            final = self.unique_person_name(name, photo_index=photo_index)
            clone = Person(new_id("n"), final, person.note)
            self.roster.append(clone)
            ids = self.photo_roster_ids(photo_index)
            ids.append(clone.id)
            self.photos[photo_index].roster_ids = ids
            existing.add(final)
            added += 1
        get_logger().info("本张照片名单新增 %d 人", added)
        return added

    def add_person(self, name: str, note: str = "") -> Person:
        """兼容入口：无照片时只入池，有照片时归到第一张照片。"""
        if not self.photos:
            final = self.unique_person_name(name)
            person = Person(id=new_id("n"), name=final, note=note)
            self.roster.append(person)
            return person
        return self.add_person_to_photo(0, name, note)

    def merge_roster(self, people: list[Person]) -> int:
        """兼容入口：导入到第一张照片（无照片时并入池）。"""
        if not self.photos:
            existing = {person.name for person in self.roster}
            added = 0
            for person in people:
                if person.name in existing:
                    continue
                self.roster.append(person)
                existing.add(person.name)
                added += 1
            return added
        return self.merge_roster_to_photo(0, people)

    # ---------- 名单纠错（改名 / 删除，供 QUndoCommand 调用） ----------

    def find_person(self, person_id: str) -> tuple[int, Person]:
        """返回 (在名单池中的位置, Person)，供删除后精确还原插入位置。"""
        for position, person in enumerate(self.roster):
            if person.id == person_id:
                return position, person
        raise KeyError(f"名单里没有这个人：{person_id}")

    def set_person_name(self, person_id: str, name: str) -> None:
        _, person = self.find_person(person_id)
        person.name = name

    def add_person_at(self, person: Person, position: int) -> None:
        self.roster.insert(min(position, len(self.roster)), person)

    def remove_person(self, person_id: str) -> tuple[int, Person]:
        position, person = self.find_person(person_id)
        self.roster.pop(position)
        return position, person

    def remove_person_from_photo(self, photo_index: int, person_id: str) -> int:
        """仅从本张照片名单移除，返回原位置供撤销还原。"""
        ids = self.photo_roster_ids(photo_index)
        position = ids.index(person_id) if person_id in ids else 0
        self.photos[photo_index].roster_ids = [x for x in ids if x != person_id]
        return position

    def add_person_to_photo_at(self, photo_index: int, person_id: str,
                               position: int) -> None:
        ids = self.photo_roster_ids(photo_index)
        ids.insert(min(position, len(ids)), person_id)
        self.photos[photo_index].roster_ids = ids

    def person_photos(self, person_id: str) -> list[int]:
        return [index for index, photo in enumerate(self.photos)
                if person_id in (photo.roster_ids or [])]

    def clear_person_references(self, person_id: str,
                                photo_index: int | None = None
                                ) -> list[tuple[int, str]]:
        """删除姓名前清空引用它的框，返回引用位置供撤销还原。

        photo_index 给定时只清本张照片（名单彼此独立）；不留悬空 name_id，
        否则计数会把它算成「已标」，但导出时查不到姓名。
        """
        refs: list[tuple[int, str]] = []
        indices = ([photo_index] if photo_index is not None
                   else range(len(self.photos)))
        for index in indices:
            for box in self.photos[index].boxes:
                if box.name_id == person_id:
                    refs.append((index, box.id))
                    box.name_id = None
        return refs

    def restore_person_references(self, person_id: str,
                                  refs: list[tuple[int, str]]) -> None:
        for photo_index, box_id in refs:
            self.set_box_name(photo_index, box_id, person_id)

    def image_path(self, photo: Photo) -> Path:
        return self.root / photo.file

    # ---------- 标注数据操作（M2，供 QUndoCommand 调用） ----------

    def find_box(self, photo_index: int, box_id: str) -> tuple[int, Box]:
        """返回 (在 boxes 中的位置, Box 对象)，供删除后精确还原插入位置。"""
        for position, box in enumerate(self.photos[photo_index].boxes):
            if box.id == box_id:
                return position, box
        raise KeyError(f"框不存在：{box_id}")

    def set_box_name(self, photo_index: int, box_id: str,
                     name_id: str | None) -> None:
        _, box = self.find_box(photo_index, box_id)
        box.name_id = name_id

    def add_box(self, photo_index: int, box: Box,
                position: int | None = None) -> None:
        boxes = self.photos[photo_index].boxes
        if position is None or position > len(boxes):
            boxes.append(box)
        else:
            boxes.insert(position, box)

    def remove_box(self, photo_index: int, box_id: str) -> tuple[int, Box]:
        position, box = self.find_box(photo_index, box_id)
        self.photos[photo_index].boxes.pop(position)
        return position, box

    def set_box_geometry(self, photo_index: int, box_id: str,
                         x: int, y: int, w: int, h: int) -> None:
        _, box = self.find_box(photo_index, box_id)
        box.x, box.y, box.w, box.h = int(x), int(y), int(w), int(h)

    def set_boxes(self, photo_index: int, boxes: list[Box]) -> None:
        """整张照片替换框列表（重新检测 / 撤销重新检测用）。"""
        self.photos[photo_index].boxes = list(boxes)

    def counts(self) -> tuple[int, int, int]:
        """三项计数：已标 / 未标 / 名单剩余。

        独立名单模式下「名单剩余」逐张照片统计（该张照片名单里尚未被本照片
        任何框使用的人数之和）；兼容模式沿用全池口径。
        """
        labeled = unlabeled = 0
        legacy = (not self.photos
                  or any(photo.roster_ids is None for photo in self.photos))
        used_all: set[str] = set()
        remaining = 0
        for index, photo in enumerate(self.photos):
            used = {box.name_id for box in photo.boxes if box.name_id}
            used_all |= used
            labeled += sum(1 for box in photo.boxes if box.name_id)
            unlabeled += sum(1 for box in photo.boxes if not box.name_id)
            if not legacy:
                remaining += sum(1 for pid in self.photo_roster_ids(index)
                                 if pid not in used)
        if legacy:
            remaining = sum(1 for person in self.roster
                            if person.id not in used_all)
        return labeled, unlabeled, remaining


def _iou(a: Box, b: Box) -> float:
    """两个框的交并比，用于重新检测后按位置迁移已确认姓名。"""
    left, top = max(a.x, b.x), max(a.y, b.y)
    right, bottom = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = a.w * a.h + b.w * b.h - intersection
    return intersection / union if union > 0 else 0.0


def transfer_names(old_boxes: list[Box], new_boxes: list[Box],
                   min_iou: float = 0.1) -> tuple[list[Box], int]:
    """重新检测后，把**已由人确认**的姓名按位置搬到新框上。

    只搬已确认的 name_id，绝不猜名、绝不给未标注框自动填名字；
    一对一占用，位置明显不重合（IoU 低于阈值）的姓名不迁移，交给用户重新确认。
    返回 (新框列表, 未能保留的姓名数)。
    """
    result = [Box(box.id, box.x, box.y, box.w, box.h) for box in new_boxes]
    taken: set[int] = set()
    lost = 0
    for old in old_boxes:
        if not old.name_id:
            continue
        best_index, best_score = None, 0.0
        for index, candidate in enumerate(result):
            if index in taken:
                continue
            score = _iou(old, candidate)
            if score > best_score:
                best_index, best_score = index, score
        if best_index is not None and best_score >= min_iou:
            result[best_index].name_id = old.name_id
            taken.add(best_index)
        else:
            lost += 1
    return result, lost


def clear_project(root: str | Path) -> list[str]:
    """就地项目：只清除软件自己写入的内容，保留用户原图与其它文件。

    一步流程后项目文件夹就是用户选中的文件夹，绝不能整夹删除。
    返回被清除的条目名；UI 层负责二次确认。
    """
    path = Path(root)
    if not (path / PROJECT_FILE).is_file():
        raise ValueError(f"拒绝清除：不是有效的活动项目（缺少 {PROJECT_FILE}）")
    detach_project_log()
    removed: list[str] = []
    for name in PROJECT_OWNED:
        target = path / name
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(name + "/")
        elif target.is_file():
            target.unlink()
            removed.append(name)
    get_logger().info("已清除标注数据：%s", "、".join(removed))
    return removed


def delete_project(root: str | Path) -> None:
    """删除整个自建项目文件夹（仅用于软件自己创建的目录，UI 不再调用）。

    一步流程下项目文件夹即用户原有文件夹，UI 一律走 ``clear_project``。
    """
    path = Path(root)
    if not (path / PROJECT_FILE).is_file():
        raise ValueError(f"拒绝删除：不是有效的活动项目（缺少 {PROJECT_FILE}）")
    detach_project_log()
    shutil.rmtree(path)
    get_logger().info("活动项目已删除")

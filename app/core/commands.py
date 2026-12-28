"""会话内撤销命令（M2）。

方案 6.3：QUndoCommand 子类覆盖关联、改绑、清空、补框、删框、拖框、缩放框，
以及名单纠错（改名 / 删除）；QUndoStack 仅当前会话有效，不落盘、不做跨会话版本历史。

命令只修改核心层的数据模型，UI 刷新与 project.json 自动保存由 on_changed 回调触发，
因此本文件不依赖任何 QWidget，可在无 QApplication 的环境下单测。
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtGui import QUndoCommand

from .project import Box, Project, new_id

ChangedCallback = Callable[[], None] | None


class _ProjectCommand(QUndoCommand):
    def __init__(self, project: Project, photo_index: int, text: str,
                 on_changed: ChangedCallback = None):
        super().__init__(text)
        self.project = project
        self.photo_index = photo_index
        self._on_changed = on_changed

    def _changed(self) -> None:
        if self._on_changed is not None:
            self._on_changed()


class AssignNameCommand(_ProjectCommand):
    """关联 / 改绑 / 清空统一为一类：设置 name_id 并记住旧值。

    一一对应：一个姓名在本张照片只贴一个框，redo 时把其它框上的同名关联摘掉
    （记住框 id，撤销时原样还原）；机器不自动推断、不猜名。
    已用姓名改绑到别的框请走拖拽，单击只做定位（见 main_window.assign_name）。
    """

    def __init__(self, project: Project, photo_index: int, box_id: str,
                 name_id: str | None, on_changed: ChangedCallback = None):
        super().__init__(project, photo_index,
                         "清空关联" if name_id is None else "关联姓名",
                         on_changed)
        self.box_id = box_id
        self._new = name_id
        _, box = project.find_box(photo_index, box_id)
        self._old = box.name_id
        self._cleared: list[str] = []

    def redo(self) -> None:
        self._cleared = []
        if self._new is not None:
            for box in self.project.photos[self.photo_index].boxes:
                if box.id != self.box_id and box.name_id == self._new:
                    self._cleared.append(box.id)
                    box.name_id = None
        self.project.set_box_name(self.photo_index, self.box_id, self._new)
        self._changed()

    def undo(self) -> None:
        self.project.set_box_name(self.photo_index, self.box_id, self._old)
        for box_id in self._cleared:
            self.project.set_box_name(self.photo_index, box_id, self._new)
        self._cleared = []
        self._changed()


class AddBoxCommand(_ProjectCommand):
    """手动补框；检测结果只是起点，不锁死。"""

    def __init__(self, project: Project, photo_index: int,
                 x: int, y: int, w: int, h: int,
                 on_changed: ChangedCallback = None):
        super().__init__(project, photo_index, "补框", on_changed)
        self.box = Box(new_id("b"), int(x), int(y), int(w), int(h))
        self._position: int | None = None

    def redo(self) -> None:
        self.project.add_box(self.photo_index, self.box, self._position)
        self._changed()

    def undo(self) -> None:
        self._position, _ = self.project.remove_box(self.photo_index, self.box.id)
        self._changed()


class RemoveBoxCommand(_ProjectCommand):
    """误检全靠手动删；撤销可把框连同原位置一起还原。"""

    def __init__(self, project: Project, photo_index: int, box_id: str,
                 on_changed: ChangedCallback = None):
        super().__init__(project, photo_index, "删框", on_changed)
        self.box_id = box_id
        self._position = 0
        self._box: Box | None = None

    def redo(self) -> None:
        self._position, self._box = self.project.remove_box(
            self.photo_index, self.box_id)
        self._changed()

    def undo(self) -> None:
        if self._box is not None:
            self.project.add_box(self.photo_index, self._box, self._position)
        self._changed()


class ReplaceBoxesCommand(_ProjectCommand):
    """重新检测：整张照片换框列表，可撤销；姓名映射由 transfer_names 负责保留。"""

    def __init__(self, project: Project, photo_index: int,
                 new_boxes: list[Box], on_changed: ChangedCallback = None):
        super().__init__(project, photo_index, "重新检测", on_changed)
        self._new = list(new_boxes)
        self._old = list(project.photos[photo_index].boxes)

    def redo(self) -> None:
        self.project.set_boxes(self.photo_index, self._new)
        self._changed()

    def undo(self) -> None:
        self.project.set_boxes(self.photo_index, self._old)
        self._changed()


class MoveResizeBoxCommand(_ProjectCommand):
    """拖框 / 缩放框统一为几何变更。"""

    def __init__(self, project: Project, photo_index: int, box_id: str,
                 x: int, y: int, w: int, h: int,
                 on_changed: ChangedCallback = None):
        super().__init__(project, photo_index, "调整框", on_changed)
        self.box_id = box_id
        self._new = (int(x), int(y), int(w), int(h))
        _, box = project.find_box(photo_index, box_id)
        self._old = (box.x, box.y, box.w, box.h)

    def redo(self) -> None:
        self.project.set_box_geometry(self.photo_index, self.box_id, *self._new)
        self._changed()

    def undo(self) -> None:
        self.project.set_box_geometry(self.photo_index, self.box_id, *self._old)
        self._changed()


class _RosterCommand(QUndoCommand):
    """名单纠错命令：跨照片生效，不依赖 photo_index。"""

    def __init__(self, project: Project, text: str,
                 on_changed: ChangedCallback = None):
        super().__init__(text)
        self.project = project
        self._on_changed = on_changed

    def _changed(self) -> None:
        if self._on_changed is not None:
            self._on_changed()


class RenamePersonCommand(_RosterCommand):
    """名单里打错字时改名；已关联框的 name_id 不变，标签自动显示新名字。"""

    def __init__(self, project: Project, person_id: str, new_name: str,
                 on_changed: ChangedCallback = None):
        super().__init__(project, "修改姓名", on_changed)
        self.person_id = person_id
        _, person = project.find_person(person_id)
        self._old = person.name
        self._new = new_name

    def redo(self) -> None:
        self.project.set_person_name(self.person_id, self._new)
        self._changed()

    def undo(self) -> None:
        self.project.set_person_name(self.person_id, self._old)
        self._changed()


class RemovePersonCommand(_RosterCommand):
    """从本张照片的名单里删掉打错的姓名。

    只清本张照片中引用它的框（名单彼此独立）；若该人不再属于任何照片名单，
    才从姓名池移除。撤销可连人、名单位置、关联一起还原。
    """

    def __init__(self, project: Project, person_id: str,
                 on_changed: ChangedCallback = None,
                 photo_index: int | None = None):
        super().__init__(project, "删除姓名", on_changed)
        self.person_id = person_id
        self.photo_index = (photo_index if photo_index is not None
                            else (project.photo_index_of_person(person_id) or 0))
        self._photo_position = 0
        self._pool_position = 0
        self._person = None
        self._refs: list[tuple[int, str]] = []
        self._pool_removed = False

    def redo(self) -> None:
        self._refs = self.project.clear_person_references(
            self.person_id, self.photo_index)
        self._photo_position = self.project.remove_person_from_photo(
            self.photo_index, self.person_id)
        if not self.project.person_photos(self.person_id):
            self._pool_position, self._person = self.project.remove_person(
                self.person_id)
            self._pool_removed = True
        self._changed()

    def undo(self) -> None:
        if self._pool_removed and self._person is not None:
            self.project.add_person_at(self._person, self._pool_position)
        self.project.add_person_to_photo_at(
            self.photo_index, self.person_id, self._photo_position)
        self.project.restore_person_references(self.person_id, self._refs)
        self._changed()

"""M2 命令层单测：redo/undo 可逆、回调触发、数据模型无特征字段。

QUndoStack 属 QtGui，可在无 QApplication 的环境下创建。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PySide6.QtGui import QUndoStack

from app.core.commands import (
    AddBoxCommand, AssignNameCommand, MoveResizeBoxCommand, RemoveBoxCommand,
    ReplaceBoxesCommand,
)
from app.core.project import Box, Photo, Project, transfer_names
from app.core.roster import parse_roster


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "活动"
        self.project = Project.create(root, "活动", [], parse_roster("甲\n乙"))
        self.project.photos.append(Photo("photos/x.jpg", [Box("b1", 0, 0, 50, 50)]))
        self.hits: list[int] = []
        self.changed = lambda: self.hits.append(1)
        self.stack = QUndoStack()
        self.stack.setUndoLimit(100)

    def push(self, command):
        self.stack.push(command)

    def test_assign_clear_and_undo(self):
        p = self.project
        self.push(AssignNameCommand(p, 0, "b1", p.roster[0].id, self.changed))
        self.assertEqual(p.counts(), (1, 0, 1))
        self.push(AssignNameCommand(p, 0, "b1", p.roster[1].id, self.changed))
        self.assertEqual(p.photos[0].boxes[0].name_id, "n2")  # 改绑
        self.push(AssignNameCommand(p, 0, "b1", None, self.changed))
        self.assertEqual(p.counts(), (0, 1, 2))  # 清空
        for _ in range(3):
            self.stack.undo()
        self.assertEqual(p.photos[0].boxes[0].name_id, None)
        for _ in range(3):
            self.stack.redo()
        self.assertEqual(p.photos[0].boxes[0].name_id, None)
        self.assertEqual(len(self.hits), 9)  # 每次 redo/undo 都刷新一次

    def test_add_remove_undo_restores_position(self):
        p = self.project
        self.push(AddBoxCommand(p, 0, 100, 100, 30, 40, self.changed))
        self.assertEqual(len(p.photos[0].boxes), 2)
        new_id = p.photos[0].boxes[-1].id
        self.push(AddBoxCommand(p, 0, 200, 200, 20, 20, self.changed))
        self.push(RemoveBoxCommand(p, 0, new_id, self.changed))
        self.assertEqual([b.id for b in p.photos[0].boxes],
                         ["b1", p.photos[0].boxes[-1].id])
        self.stack.undo()  # 撤销删框，须回到原来的第 2 位
        self.assertEqual([b.id for b in p.photos[0].boxes][1], new_id)
        self.assertEqual(p.photos[0].boxes[1].x, 100)
        self.stack.undo()  # 撤销第二个补框
        self.stack.undo()  # 撤销第一个补框
        self.assertEqual([b.id for b in p.photos[0].boxes], ["b1"])

    def test_move_resize_undo(self):
        p = self.project
        self.push(MoveResizeBoxCommand(p, 0, "b1", 10, 20, 60, 70, self.changed))
        self.assertEqual((p.photos[0].boxes[0].x, p.photos[0].boxes[0].h), (10, 70))
        self.stack.undo()
        self.assertEqual((p.photos[0].boxes[0].x, p.photos[0].boxes[0].h), (0, 50))
        self.stack.redo()
        self.assertEqual((p.photos[0].boxes[0].x, p.photos[0].boxes[0].h), (10, 70))

    def test_full_undo_redo_chain(self):
        p = self.project
        self.push(AssignNameCommand(p, 0, "b1", "n1", self.changed))
        self.push(MoveResizeBoxCommand(p, 0, "b1", 5, 5, 80, 90, self.changed))
        self.push(AddBoxCommand(p, 0, 300, 300, 25, 25, self.changed))
        last_id = p.photos[0].boxes[-1].id
        self.push(RemoveBoxCommand(p, 0, last_id, self.changed))
        while self.stack.canUndo():
            self.stack.undo()
        self.assertEqual(p.counts(), (0, 1, 2))
        self.assertEqual([b.x for b in p.photos[0].boxes], [0])
        while self.stack.canRedo():
            self.stack.redo()
        self.assertEqual(p.counts(), (1, 0, 1))
        self.assertEqual((p.photos[0].boxes[0].x, p.photos[0].boxes[0].w), (5, 80))
        self.assertEqual(len(p.photos[0].boxes), 1)


class TransferNamesTests(unittest.TestCase):
    def test_only_confirmed_names_move_by_position(self):
        old = [Box("o1", 10, 10, 50, 50, "n1"),
               Box("o2", 100, 10, 50, 50),        # 未标注：绝不能猜名
               Box("o3", 200, 10, 50, 50, "n3")]
        new = [Box("b1", 12, 12, 48, 48),
               Box("b2", 202, 12, 48, 48),
               Box("b3", 400, 400, 30, 30)]
        result, lost = transfer_names(old, new)
        self.assertEqual([b.name_id for b in result], ["n1", "n3", None])
        self.assertEqual(lost, 0)
        self.assertEqual({k for b in result for k in b.to_dict()},
                         {"id", "x", "y", "w", "h", "name_id"})

    def test_no_overlap_reports_lost_name(self):
        old = [Box("o1", 10, 10, 50, 50, "n1")]
        new = [Box("b1", 500, 500, 50, 50)]
        result, lost = transfer_names(old, new)
        self.assertEqual(lost, 1)
        self.assertIsNone(result[0].name_id)  # 不强行套名字

    def test_one_to_one_no_duplicate_name(self):
        old = [Box("o1", 10, 10, 50, 50, "n1"),
               Box("o2", 12, 12, 48, 48, "n2")]
        new = [Box("b1", 10, 10, 50, 50)]
        result, lost = transfer_names(old, new)
        self.assertEqual(sum(1 for b in result if b.name_id), 1)
        self.assertEqual(lost, 1)


class ReplaceBoxesCommandTests(unittest.TestCase):
    def test_redetect_replace_is_undoable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "活动"
            p = Project.create(root, "活动", [], parse_roster("甲"))
            old = [Box("b1", 10, 10, 50, 50, "n1")]
            p.photos.append(Photo("photos/x.jpg", old))
            stack = QUndoStack()
            stack.push(ReplaceBoxesCommand(
                p, 0, [Box("b9", 12, 12, 48, 48, "n1")]))
            self.assertEqual([b.id for b in p.photos[0].boxes], ["b9"])
            self.assertEqual(p.counts(), (1, 0, 0))
            stack.undo()
            self.assertEqual([b.id for b in p.photos[0].boxes], ["b1"])
            self.assertEqual(p.photos[0].boxes[0].name_id, "n1")


if __name__ == "__main__":
    unittest.main()

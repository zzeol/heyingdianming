"""名单纠错回归：打错字可改名 / 可删除，且关联、撤销、导出保持一致。

覆盖：名字清洗与同名编号、改名命令可逆、删除时清空悬空 name_id 并可连人带
关联一起撤销、落盘与 CSV/清单一致、面板入口（按钮/右键/F2/Delete）、
主窗口确认与取消、双击不误触发改名。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

import cv2
import numpy as np

from app.core.commands import RemovePersonCommand, RenamePersonCommand
from app.core.export import unrecognized_checklist, write_csv_checklist
from app.core.log import detach_project_log
from app.core.project import Box, Photo, Project
from app.core.roster import parse_roster
from app.ui.main_window import MainWindow
from app.ui.roster_panel import RosterPanel

_app = QApplication.instance() or QApplication([])


def make_image(path: Path) -> Path:
    img = np.full((480, 640, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


class ProjectRenameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "活动"
        self.project = Project.create(root, "活动", [],
                                      parse_roster("周士钱\n李伟\n李伟"))
        self.project.photos.append(Photo("photos/x.jpg", [
            Box("b1", 0, 0, 50, 50, self.project.roster[0].id),
            Box("b2", 80, 0, 50, 50, self.project.roster[1].id),
        ]))
        self.stack = QUndoStack()
        self.hits: list[int] = []
        self.changed = lambda: self.hits.append(1)

    def test_unique_person_name_cleans_and_numbers_duplicates(self):
        p = self.project
        pid = p.roster[0].id
        self.assertEqual(p.unique_person_name("  周 士 全  ", exclude_id=pid),
                         "周 士 全")
        self.assertEqual(p.unique_person_name("李伟", exclude_id=pid), "李伟(3)")
        self.assertEqual(p.unique_person_name("周士钱", exclude_id=pid), "周士钱")
        with self.assertRaises(ValueError):
            p.unique_person_name("   ", exclude_id=pid)

    def test_rename_command_is_reversible_and_keeps_associations(self):
        p = self.project
        pid = p.roster[0].id
        cmd = RenamePersonCommand(p, pid, "周士全", self.changed)
        self.stack.push(cmd)
        self.assertEqual(p.roster[0].name, "周士全")
        self.assertEqual(p.photos[0].boxes[0].name_id, pid)
        self.assertEqual(p.counts(), (2, 0, 1))
        self.stack.undo()
        self.assertEqual(p.roster[0].name, "周士钱")
        self.stack.redo()
        self.assertEqual(p.roster[0].name, "周士全")
        self.assertEqual(len(self.hits), 3)

    def test_remove_command_clears_refs_and_undo_restores_everything(self):
        p = self.project
        pid = p.roster[0].id
        self.stack.push(RemovePersonCommand(p, pid, self.changed))
        self.assertEqual(len(p.roster), 2)
        self.assertIsNone(p.photos[0].boxes[0].name_id)
        self.assertEqual(p.photos[0].boxes[1].name_id, p.roster[0].id)
        self.assertEqual(p.counts(), (1, 1, 1))  # 不留悬空 id 被误算成已标
        self.assertEqual(len(p.photos[0].boxes), 2)
        self.stack.undo()
        self.assertEqual([x.name for x in p.roster], ["周士钱", "李伟", "李伟(2)"])
        self.assertEqual(p.roster[0].id, pid)
        self.assertEqual(p.photos[0].boxes[0].name_id, pid)
        self.assertEqual(p.counts(), (2, 0, 1))

    def test_removed_person_not_in_saved_json_or_exports(self):
        p = self.project
        pid = p.roster[0].id
        self.stack.push(RemovePersonCommand(p, pid))
        p.save()
        data = json.loads((p.root / "project.json").read_text(encoding="utf-8"))
        self.assertNotIn(pid, [person["id"] for person in data["roster"]])
        self.assertIsNone(data["photos"][0]["boxes"][0]["name_id"])
        reloaded = Project.load(p.root)
        self.assertEqual(reloaded.counts(), (1, 1, 1))
        csv_path = write_csv_checklist(p)
        text = csv_path.read_text(encoding="utf-8-sig")
        self.assertNotIn("周士钱", text)
        self.assertIn("x.jpg,1,,否", text)
        self.assertNotIn("周士钱", unrecognized_checklist(p))


class RosterPanelTests(unittest.TestCase):
    def setUp(self):
        self.panel = RosterPanel()
        self.addCleanup(self.panel.close)
        self.people = parse_roster("周士钱\n李伟")
        self.panel.set_roster(self.people)

    def _select_first(self):
        self.panel.list_widget.setCurrentRow(0)

    def test_buttons_disabled_without_selection_then_enabled(self):
        self.assertFalse(self.panel.rename_button.isEnabled())
        self.assertFalse(self.panel.remove_button.isEnabled())
        self._select_first()
        self.assertTrue(self.panel.rename_button.isEnabled())
        self.assertTrue(self.panel.remove_button.isEnabled())

    def test_buttons_emit_selected_person_id(self):
        self._select_first()
        renamed, removed = [], []
        self.panel.rename_person_requested.connect(renamed.append)
        self.panel.remove_person_requested.connect(removed.append)
        self.panel.rename_button.click()
        self.panel.remove_button.click()
        self.assertEqual(renamed, [self.people[0].id])
        self.assertEqual(removed, [self.people[0].id])

    def test_f2_and_delete_keys_emit_requests(self):
        self._select_first()
        renamed, removed = [], []
        self.panel.rename_person_requested.connect(renamed.append)
        self.panel.remove_person_requested.connect(removed.append)
        QTest.keyClick(self.panel.list_widget, Qt.Key.Key_F2)
        QTest.keyClick(self.panel.list_widget, Qt.Key.Key_Delete)
        self.assertEqual(renamed, [self.people[0].id])
        self.assertEqual(removed, [self.people[0].id])

    def test_refresh_keeps_selection_and_double_click_never_renames(self):
        self._select_first()
        self.panel.set_roster(self.people)
        self.assertEqual(self.panel.list_widget.currentRow(), 0)
        renamed = []
        self.panel.rename_person_requested.connect(renamed.append)
        QTest.mouseDClick(self.panel.list_widget.viewport(),
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                          self.panel.list_widget.visualItemRect(
                              self.panel.list_widget.item(0)).center())
        QApplication.processEvents()
        self.assertEqual(renamed, [], "双击承担关联，不能顺带触发改名")

    def test_no_project_disables_edit_buttons(self):
        self._select_first()
        self.panel.set_actions_enabled(False)
        self.assertFalse(self.panel.rename_button.isEnabled())
        self.assertFalse(self.panel.remove_button.isEnabled())


class MainWindowRosterEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(detach_project_log)
        base = Path(self.tmp.name)
        img = make_image(base / "合影.jpg")
        self.root = base / "活动"
        p = Project.create(self.root, "活动", [str(img)],
                           parse_roster("周士钱\n李伟"))
        p.photos[0].boxes = [Box("b1", 10, 10, 50, 50, p.roster[0].id),
                             Box("b2", 80, 10, 50, 50)]
        p.save()
        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.assertTrue(self.window.load_project(self.root))
        QApplication.processEvents()
        self.bad_id = self.window.project.roster[0].id

    def test_rename_typo_then_undo_and_saved(self):
        w = self.window
        with patch("app.ui.main_window.QInputDialog.getText",
                   return_value=("周士全", True)):
            w.rename_person(self.bad_id)
        self.assertEqual(w.project.roster[0].name, "周士全")
        # 已关联框不受影响，画布标签直接显示新名字
        self.assertEqual(w.project.photos[0].boxes[0].name_id, self.bad_id)
        self.assertIn("周士全", [it.name for it in w.canvas._box_items if it.name])
        data = json.loads((self.root / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(data["roster"][0]["name"], "周士全")
        w.undo_stack.undo()
        self.assertEqual(w.project.roster[0].name, "周士钱")

    def test_rename_blank_or_cancel_does_nothing(self):
        w = self.window
        with patch("app.ui.main_window.QInputDialog.getText",
                   return_value=("周士全", False)):
            w.rename_person(self.bad_id)
        with patch("app.ui.main_window.QInputDialog.getText",
                   return_value=("  ", True)), \
             patch("app.ui.main_window.QMessageBox.warning"):
            w.rename_person(self.bad_id)
        self.assertEqual(w.project.roster[0].name, "周士钱")
        self.assertEqual(w.undo_stack.count(), 0)

    def test_remove_confirmed_then_undo_restores_person_and_association(self):
        w = self.window
        w.on_box_clicked("b1")
        with patch("app.ui.main_window.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes) as confirm:
            w.remove_person(self.bad_id)
        self.assertIn("已关联 1 个人脸框", confirm.call_args.args[2])
        self.assertEqual(len(w.project.roster), 1)
        self.assertEqual(len(w.project.photos[0].boxes), 2)
        self.assertIsNone(w.project.photos[0].boxes[0].name_id)
        self.assertEqual(w.project.counts(), (0, 2, 1))
        self.assertNotIn("周士钱", [it.name for it in w.canvas._box_items if it.name])
        w.undo_stack.undo()
        self.assertEqual(w.project.roster[0].name, "周士钱")
        self.assertEqual(w.project.photos[0].boxes[0].name_id, self.bad_id)

    def test_remove_cancelled_keeps_everything(self):
        w = self.window
        with patch("app.ui.main_window.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.No):
            w.remove_person(self.bad_id)
        self.assertEqual(len(w.project.roster), 2)
        self.assertEqual(w.project.photos[0].boxes[0].name_id, self.bad_id)

    def test_panel_button_triggers_real_rename_flow(self):
        w = self.window
        w.roster_panel.list_widget.setCurrentRow(0)
        with patch("app.ui.main_window.QInputDialog.getText",
                   return_value=("周士全", True)):
            w.roster_panel.rename_button.click()
        self.assertEqual(w.project.roster[0].name, "周士全")


if __name__ == "__main__":
    unittest.main()

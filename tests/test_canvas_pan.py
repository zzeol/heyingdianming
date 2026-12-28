"""放大后抓手光标与上下左右平移（offscreen，不弹真实窗口、不联网）。

覆盖：放大后自动张手/按下握拳、悬停人脸框不显示手型、空白处左键平移、
中键与空格+左键在人脸框上平移且不误拖框、首次放大一次性提示、滚轮刷新光标。

运行：QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.log import detach_project_log
from app.core.project import Box, Project
from app.core.roster import parse_roster
from app.ui.canvas import Canvas
from app.ui.main_window import MainWindow

_app = QApplication.instance() or QApplication([])


def make_image(path: Path, width: int = 640, height: int = 480) -> Path:
    img = np.full((height, width, 3), 210, dtype=np.uint8)
    ok, buffer = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buffer.tobytes())
    return path


def drag(widget, button, start: QPoint, delta: QPoint,
         modifiers=Qt.KeyboardModifier.NoModifier):
    end = start + delta
    QTest.mousePress(widget, button, modifiers, start)
    QApplication.processEvents()
    QTest.mouseMove(widget, end)
    QApplication.processEvents()
    QTest.mouseRelease(widget, button, modifiers, end)
    QApplication.processEvents()


class CanvasPanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.canvas = Canvas()
        self.canvas.resize(600, 400)
        self.canvas.show()
        QApplication.processEvents()
        img = make_image(Path(self.tmp.name) / "合影.jpg")
        self.assertTrue(self.canvas.load_image(str(img)))
        self.canvas.set_boxes([
            {"id": "b1", "x": 100, "y": 100, "w": 80, "h": 80,
             "name_id": None}])
        self.addCleanup(self.canvas.close)

    def zoom_in(self, factor: float = 3.0):
        self.canvas.scale(factor, factor)
        self.canvas._update_cursor()
        QApplication.processEvents()

    def cursor_shape(self):
        return self.canvas.cursor().shape()

    def box_point(self) -> QPoint:
        item = self.canvas._box_items[0]
        return self.canvas.mapFromScene(item.rect().center())

    def blank_point(self) -> QPoint:
        # 场景右下角空白，避开人脸框与照片边界
        return self.canvas.mapFromScene(QPointF(600, 440))

    def test_fit_shows_arrow_wheel_zoom_shows_open_hand(self):
        self.assertFalse(self.canvas.can_pan())
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.ArrowCursor)
        ev = QWheelEvent(QPointF(200, 200), QPointF(200, 200),
                         QPoint(0, 0), QPoint(0, 120),
                         Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        for _ in range(6):
            self.canvas.wheelEvent(ev)
        QApplication.processEvents()
        self.assertTrue(self.canvas.can_pan(), "滚轮放大后应超出视口、可平移")
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.OpenHandCursor)

    def test_left_drag_on_blank_pans_in_all_directions(self):
        self.zoom_in()
        start = self.blank_point()
        vp = self.canvas.viewport()
        hbar, vbar = self.canvas.horizontalScrollBar(), self.canvas.verticalScrollBar()
        initial = (hbar.value(), vbar.value())
        # 先向右下拖，再向左上拖回，验证上下左右四个方向都能移动
        QTest.mousePress(vp, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, start)
        QApplication.processEvents()
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.ClosedHandCursor)
        QTest.mouseMove(vp, start + QPoint(40, 30))
        QApplication.processEvents()
        first = (hbar.value(), vbar.value())
        QTest.mouseMove(vp, start - QPoint(20, 10))
        QApplication.processEvents()
        second = (hbar.value(), vbar.value())
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, start - QPoint(20, 10))
        QApplication.processEvents()
        self.assertNotEqual(first, initial, "拖动应改变水平/垂直滚动位置")
        self.assertGreater(second[0], first[0], "向左拖应让水平位置回移")
        self.assertGreater(second[1], first[1], "向上拖应让垂直位置回移")
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.OpenHandCursor)

    def test_middle_drag_over_box_pans_without_moving_box(self):
        self.zoom_in()
        before = self.canvas._box_items[0].geometry()
        hbar = self.canvas.horizontalScrollBar()
        v0 = hbar.value()
        drag(self.canvas.viewport(), Qt.MouseButton.MiddleButton,
             self.box_point(), QPoint(40, 25))
        self.assertEqual(self.canvas._box_items[0].geometry(), before,
                         "中键平移不能误拖人脸框")
        self.assertNotEqual(hbar.value(), v0)

    def test_space_left_drag_over_box_pans_without_moving_box(self):
        self.zoom_in()
        QTest.keyPress(self.canvas, Qt.Key.Key_Space)
        QApplication.processEvents()
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.OpenHandCursor)
        before = self.canvas._box_items[0].geometry()
        hbar = self.canvas.horizontalScrollBar()
        v0 = hbar.value()
        drag(self.canvas.viewport(), Qt.MouseButton.LeftButton,
             self.box_point(), QPoint(35, 20))
        self.assertEqual(self.canvas._box_items[0].geometry(), before)
        self.assertNotEqual(hbar.value(), v0)
        QTest.keyRelease(self.canvas, Qt.Key.Key_Space)
        QApplication.processEvents()
        # 松开空格后左键在框上恢复为拖框，不再是平移
        h1 = hbar.value()
        drag(self.canvas.viewport(), Qt.MouseButton.LeftButton,
             self.box_point(), QPoint(10, 8))
        self.assertEqual(hbar.value(), h1)

    def test_hovering_box_shows_move_cursor_not_hand(self):
        self.zoom_in(2.0)
        # 把照片左上角滚到视口内，确保框与空白点都是视口内的真实鼠标事件
        self.canvas.horizontalScrollBar().setValue(0)
        self.canvas.verticalScrollBar().setValue(0)
        QApplication.processEvents()
        QTest.mouseMove(self.canvas.viewport(), self.box_point())
        QApplication.processEvents()
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.SizeAllCursor,
                         "框上不能显示手型，否则会误导成能平移照片")
        blank = self.canvas.mapFromScene(QPointF(250, 180))
        QTest.mouseMove(self.canvas.viewport(), blank)
        QApplication.processEvents()
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.OpenHandCursor)

    def test_add_mode_and_space_pan_gesture_priority(self):
        self.canvas.set_mode(Canvas.MODE_ADD)
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.CrossCursor)
        QTest.keyPress(self.canvas, Qt.Key.Key_Space)
        QApplication.processEvents()
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.OpenHandCursor)
        hbar = self.canvas.horizontalScrollBar()
        # 补框模式下空格+左键仍是平移，不会拖出补框矩形
        self.canvas.scale(3, 3)
        v0 = hbar.value()
        before = len(self.canvas._box_items)
        drag(self.canvas.viewport(), Qt.MouseButton.LeftButton,
             self.blank_point(), QPoint(30, 20))
        self.assertNotEqual(hbar.value(), v0)
        self.assertEqual(len(self.canvas._box_items), before)
        QTest.keyRelease(self.canvas, Qt.Key.Key_Space)
        QApplication.processEvents()
        self.assertEqual(self.cursor_shape(), Qt.CursorShape.CrossCursor)


class PanHintWindowTests(unittest.TestCase):
    def test_toolbar_has_no_hand_button_and_hint_shows_once(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(detach_project_log)
        base = Path(tmp.name)
        img = make_image(base / "合影.jpg")
        root = base / "活动"
        p = Project.create(root, "活动", [str(img)], parse_roster("张伟"))
        p.photos[0].boxes = [Box("b1", 10, 10, 50, 50)]
        p.save()
        w = MainWindow()
        self.addCleanup(w.close)
        self.assertTrue(w.load_project(root))
        self.assertFalse(hasattr(w, "act_hand"), "工具栏不应再有「平移浏览」按钮")
        hints: list[str] = []
        w.canvas.pan_hint.connect(hints.append)
        ev = QWheelEvent(QPointF(200, 200), QPointF(200, 200),
                         QPoint(0, 0), QPoint(0, 120),
                         Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier,
                         Qt.ScrollPhase.NoScrollPhase, False)
        for _ in range(6):
            w.canvas.wheelEvent(ev)
        QApplication.processEvents()
        self.assertEqual(len(hints), 1, "首次放大提示只弹一次，不反复打扰")
        self.assertIn("空格", hints[0])
        self.assertIn("中键", hints[0])


if __name__ == "__main__":
    unittest.main()

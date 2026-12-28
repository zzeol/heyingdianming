"""标注画布（M2 + 界面姓名标签）：原图 + 人脸框 + 姓名标签。

对应决策：
- 分支 5①：检测框可手动增/删/拖/缩放，检测结果只是起点不锁死
- 分支 4③：点框 + 名单点选/拖拽关联（拖拽 MIME 由本画布接受）
- 分支 4①②：框下方带底色短标签、字号随框宽自适应、就近避让 + 引导线；
  虚线 = 未标注，未标注留空，不显示编号与置信度
- 分支 5②：误检一律手动删，画布不做自动过滤

交互约定：选择模式下左键点框（或框下方姓名标签）可选中并拖动，
空白处左键拖动为平移；补框模式下左键拖出矩形即新增框。滚轮缩放保持。
选中态与右侧名单双向联动：点标签等价于点它所属的框，会发出 box_clicked。
图片放大到超出视口后光标自动变「张开的手」表示可拖动，按住变「握紧的手」；
中键拖动或空格+左键拖动可在任意位置（包括人脸框上）上下左右平移，不会误拖框。
悬停在人脸框上不显示手型，避免「看着能拖、实际在拖框」的误导。
姓名标签为纯视觉子项，不接受鼠标；其排版规则与 M3 导出图共用同一套约定：
密集合影里标签优先留在本人框附近，小幅错位时画引导线连回框底，
不再为了"不遮人脸"把姓名推到几百像素外的空隙。
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView,
)

from ..core.layout import plan_tag_layout
from .drag import PERSON_MIME

COLOR_UNLABELED = QColor("#E8541F")
COLOR_LABELED = QColor("#2F6FED")
COLOR_SELECTED = QColor("#0B8F4B")
COLOR_TAG_BG = QColor("#2F6FED")     # 标签底色与已标注框同色系
TAG_FONT_FAMILY = "Microsoft YaHei"  # Windows 系统自带，规避字体再分发许可
TAG_MIN_FONT = 9.0
TAG_MAX_FONT = 22.0
MIN_BOX_SIZE = 8
HANDLE_HIT_TOLERANCE = 14  # 场景单位：右下角命中容差，便于小框也好抓


class _HandleItem(QGraphicsRectItem):
    """选中框右下角的缩放手柄（纯视觉指示）。

    不接受鼠标事件，让事件落到父 BoxItem 由其自行判定缩放/拖动，
    避开 Qt 子项 movable 事件传播到父项的不确定性。
    """

    def __init__(self, owner: "BoxItem"):
        super().__init__(QRectF(-6, -6, 12, 12), owner)
        self.setBrush(QBrush(COLOR_SELECTED))
        pen = QPen(QColor("#FFFFFF"))
        pen.setWidthF(1.5)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setVisible(False)


class _NameTagItem(QGraphicsItem):
    """框下方的姓名标签（纯视觉，不接受鼠标事件）。

    分支 4②：带底色的短标签贴在框下方，字号随框宽自适应、人多时自动缩小
    并就近错位避让；离框稍远时画引导线连回框底，保证姓名归属可读；
    不显示编号与置信度；未标注框不创建本项。
    """

    PAD_X_RATIO = 0.34
    PAD_Y_RATIO = 0.20
    LEADER_MIN_GAP = 12.0    # 标签离框超过这个距离才画引导线（场景单位）

    def __init__(self, owner: "BoxItem", name: str):
        super().__init__(owner)
        self._name = name
        self._font = QFont(TAG_FONT_FAMILY)
        self._font.setBold(True)
        self._w = 0.0
        self._h = 0.0
        self._pad_y = 0.0
        self._leader: tuple[float, float] | None = None
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(1)

    def set_font_size(self, size: float) -> None:
        """按字号重算标签尺寸；字号由框宽与姓名字数决定。"""
        self._font.setPointSizeF(size)
        metrics = QFontMetricsF(self._font)
        pad_x = size * self.PAD_X_RATIO
        self._pad_y = size * self.PAD_Y_RATIO
        self.prepareGeometryChange()
        self._w = metrics.horizontalAdvance(self._name) + 2 * pad_x
        self._h = metrics.height() + 2 * self._pad_y

    def set_leader(self, x: float, y: float) -> None:
        """记录框底边中心在标签局部坐标中的位置，需要时画一条引导线连回去。

        密集合影里标签难免小幅错位，引导线保证「这个姓名属于哪个框」永远可读。
        """
        self.prepareGeometryChange()
        end_x = self._w / 2
        if ((x - end_x) ** 2 + y ** 2) ** 0.5 <= self.LEADER_MIN_GAP:
            self._leader = None
        else:
            self._leader = (x, y)

    def has_leader(self) -> bool:
        return self._leader is not None

    def size(self) -> tuple[float, float]:
        return (self._w, self._h)

    def font_size(self) -> float:
        return self._font.pointSizeF()

    def text(self) -> str:
        return self._name

    def boundingRect(self) -> QRectF:
        rect = QRectF(0, 0, self._w, self._h)
        if self._leader is not None:
            x, y = self._leader
            rect = rect.united(QRectF(min(x, self._w / 2), min(y, 0),
                                     abs(x - self._w / 2), abs(y))
                               .adjusted(-3, -3, 3, 3))
        return rect

    def paint(self, painter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._leader is not None:
            start = QPointF(*self._leader)
            end = QPointF(self._w / 2, 0)
            outline = QPen(QColor(10, 20, 40, 170))
            outline.setWidthF(3.2)
            outline.setCosmetic(True)
            painter.setPen(outline)
            painter.drawLine(start, end)
            line = QPen(QColor(255, 255, 255, 230))
            line.setWidthF(1.6)
            line.setCosmetic(True)
            painter.setPen(line)
            painter.drawLine(start, end)
        tag_rect = QRectF(0, 0, self._w, self._h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(COLOR_TAG_BG))
        painter.drawRoundedRect(tag_rect, self._h * 0.28, self._h * 0.28)
        painter.setFont(self._font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, self._name)


class BoxItem(QGraphicsRectItem):
    """一个人脸框。rect 用图像绝对坐标，拖动产生 pos 偏移；几何提交时合并两者。"""

    def __init__(self, box: dict, canvas: "Canvas", name: str | None = None):
        super().__init__(QRectF(box["x"], box["y"], box["w"], box["h"]))
        self.canvas = canvas
        self.box_id = box["id"]
        self.labeled = bool(box.get("name_id"))
        self.name = name
        self.source = (box["x"], box["y"], box["w"], box["h"])
        self._updating = False
        self._resizing = False
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        self.setPen(self._make_pen(False))
        self._handle = _HandleItem(self)
        self._tag = _NameTagItem(self, name) if name else None
        self.sync_handle()
        self.sync_tag()

    def _make_pen(self, selected: bool) -> QPen:
        color = COLOR_SELECTED if selected else (
            COLOR_LABELED if self.labeled else COLOR_UNLABELED)
        pen = QPen(color)
        pen.setWidthF(2.6 if selected else 2.0)
        pen.setCosmetic(True)  # 线宽不随合影缩放变细
        if not self.labeled:
            pen.setStyle(Qt.PenStyle.DashLine)
        return pen

    def sync_handle(self) -> None:
        self._handle.setPos(self.rect().bottomRight())

    def sync_tag(self) -> None:
        """字号随框宽自适应，并把标签复位到框下方（避让由 Canvas 统一布局）。"""
        if self._tag is None:
            return
        width = self.rect().width()
        size = width * 0.9 / max(2, len(self.name))
        size = max(TAG_MIN_FONT, min(TAG_MAX_FONT, size))
        self._tag.set_font_size(size)
        tag_w, _ = self._tag.size()
        self.place_tag(self.rect().x() + (width - tag_w) / 2,
                       self.rect().bottom() + 2)

    def place_tag(self, x: float, y: float) -> None:
        """位置为父项（框）局部坐标，随框拖动自动跟随。"""
        if self._tag is not None:
            self._tag.setPos(x, y)
            rect = self.rect()
            self._tag.set_leader(rect.x() + rect.width() / 2 - x,
                                 rect.bottom() - y)

    def tag_rect(self) -> QRectF | None:
        if self._tag is None:
            return None
        p = self._tag.pos()
        w, h = self._tag.size()
        return QRectF(p.x(), p.y(), w, h)

    def geometry(self) -> tuple[int, int, int, int]:
        rect = self.rect().translated(self.pos())
        return (round(rect.x()), round(rect.y()),
                round(rect.width()), round(rect.height()))

    def resize_from_handle(self, pos: QPointF) -> None:
        if self._updating:
            return
        rect = self.rect()
        width = max(MIN_BOX_SIZE, pos.x() - rect.x())
        height = max(MIN_BOX_SIZE, pos.y() - rect.y())
        self._updating = True
        self.setRect(QRectF(rect.x(), rect.y(), width, height))
        self._updating = False
        self.sync_tag()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            selected = bool(value)
            self.setPen(self._make_pen(selected))
            self._handle.setVisible(selected)
        return super().itemChange(change, value)

    def _hit_handle(self, pos: QPointF) -> bool:
        corner = self.rect().bottomRight()
        return (abs(pos.x() - corner.x()) <= HANDLE_HIT_TOLERANCE
                and abs(pos.y() - corner.y()) <= HANDLE_HIT_TOLERANCE)

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.LeftButton
                and self.isSelected() and self._hit_handle(event.pos())):
            self._resizing = True
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resizing:
            self.resize_from_handle(event.pos())
            self.sync_handle()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._resizing:
            self._resizing = False
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            event.accept()
            self.canvas.emit_geometry(self)
            return
        super().mouseReleaseEvent(event)
        self.canvas.emit_geometry(self)


class Canvas(QGraphicsView):
    box_clicked = Signal(str)                          # 选中框 id；空串表示取消选中
    box_geometry_changed = Signal(str, int, int, int, int)
    box_add_requested = Signal(int, int, int, int)
    box_delete_requested = Signal(str)
    name_dropped = Signal(str, str)                    # (box_id, person_id)
    mode_changed = Signal(str)                         # Esc 退出补框模式时同步工具栏
    pan_hint = Signal(str)                             # 首次放大时给状态栏的一次性提示

    MODE_SELECT = "select"
    MODE_ADD = "add"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)  # 平移自行实现，避免吞掉 item 交互
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setBackgroundBrush(QColor("#F2F3F5"))
        self.setAcceptDrops(True)
        # 开启鼠标跟踪，未按键时也能收到 mouseMoveEvent，才能按悬停位置切换光标
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self._pixmap_item = None
        self._box_items: list[BoxItem] = []
        self._mode = self.MODE_SELECT
        self._selected_id: str | None = None
        self._panning = False
        self._tag_pressed = False
        self._pan_start = QPoint()
        self._space_held = False
        self._hover_box = False
        self._pan_hint_shown = False
        self._add_start: QPointF | None = None
        self._rubber: QGraphicsRectItem | None = None
        self._annotations_visible = True
        self._update_cursor()

    # ---------- 数据装载 ----------

    def load_image(self, path: str) -> bool:
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return False
        self._scene.clear()
        self._box_items.clear()
        self._rubber = None
        self._selected_id = None
        self._pixmap_item = self._scene.addPixmap(pixmap)
        self._scene.setSceneRect(pixmap.rect())
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self._update_cursor()
        return True

    def clear(self) -> None:
        self._scene.clear()
        self._pixmap_item = None
        self._box_items.clear()
        self._rubber = None
        self._selected_id = None

    def set_boxes(self, boxes: list[dict],
                  names: dict[str, str] | None = None) -> None:
        for item in self._box_items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        self._box_items.clear()
        lookup = names or {}
        for box in boxes:
            name = lookup.get(box.get("name_id") or "")
            item = BoxItem(box, self, name)
            item.setVisible(self._annotations_visible)
            self._scene.addItem(item)
            self._box_items.append(item)
        self._layout_tags()

    def set_annotations_visible(self, visible: bool) -> None:
        """隐藏/显示照片上的姓名标签与人脸框，方便查看原图。

        仅切换视图状态，不改动项目数据，也不影响导出标注图。
        """
        self._annotations_visible = bool(visible)
        for item in self._box_items:
            item.setVisible(self._annotations_visible)
            if self._annotations_visible:
                item._handle.setVisible(item.isSelected())

    def annotations_visible(self) -> bool:
        return self._annotations_visible

    def _layout_tags(self) -> None:
        """标签避让：与导出标注图共用 `core.layout.plan_tag_layout`。

        局部坐标系与框 rect 一致（set_boxes 重建后 pos 均为 0），
        因此标签作为框子项可随拖动自动跟随，无需逐帧重排。
        """
        tagged = [item for item in self._box_items if item._tag is not None]
        if not tagged:
            return
        tagged.sort(key=lambda it: (it.rect().y(), it.rect().x()))

        def as_tuple(rect: QRectF) -> tuple[float, float, float, float]:
            return (rect.x(), rect.y(), rect.width(), rect.height())

        faces = [as_tuple(item.rect()) for item in self._box_items]
        bounds = as_tuple(self._scene.sceneRect())
        items = [(as_tuple(item.tag_rect()), as_tuple(item.rect()))
                 for item in tagged]
        # 密集合影用「就近优先」：宁可轻微压住旁人脸，也不让姓名跑到别人身上
        placed = plan_tag_layout(items, faces, bounds, prefer_near=True)
        for item, (x, y, _w, _h) in zip(tagged, placed):
            item.place_tag(x, y)

    def set_selected(self, box_id: str | None) -> None:
        """外部（名单联动 / 撤销后）同步选中态。"""
        self._selected_id = box_id or None
        for item in self._box_items:
            item.setSelected(item.box_id == self._selected_id)

    def focus_box(self, box_id: str | None) -> bool:
        """名单 → 图片：选中指定框并在放大时滚动到可见，返回是否找到。

        只滚动不缩放（ensureVisible 不改缩放级别），避免联动时画面突然跳动。
        """
        self.set_selected(box_id)
        if not box_id:
            return False
        item = next((it for it in self._box_items if it.box_id == box_id), None)
        if item is None:
            return False
        self.ensureVisible(item.sceneBoundingRect())
        return True

    def current_box_id(self) -> str | None:
        return self._selected_id

    # ---------- 模式 ----------

    def set_mode(self, mode: str) -> None:
        self._mode = mode if mode == self.MODE_ADD else self.MODE_SELECT
        if self._mode == self.MODE_SELECT and self._rubber is not None:
            self._scene.removeItem(self._rubber)
            self._rubber = None
        self._update_cursor()

    def mode(self) -> str:
        return self._mode

    def can_pan(self) -> bool:
        """当前缩放是否让照片超出视口（即可上下左右平移）。

        用视口矩形反算场景范围，不依赖滚动条是否已异步更新。
        """
        if self._pixmap_item is None:
            return False
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        scene = self._scene.sceneRect()
        return (scene.width() > visible.width() + 1
                or scene.height() > visible.height() + 1)

    def _update_cursor(self) -> None:
        if self._panning:
            shape = Qt.CursorShape.ClosedHandCursor
        elif self._space_held:
            shape = Qt.CursorShape.OpenHandCursor   # 空格临时抓手，框上也算
        elif self._mode == self.MODE_ADD:
            shape = Qt.CursorShape.CrossCursor
        elif self._hover_box:
            shape = Qt.CursorShape.SizeAllCursor    # 这里拖的是人脸框，不是照片
        elif self.can_pan():
            shape = Qt.CursorShape.OpenHandCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        self.setCursor(shape)

    def _pan_gesture(self, event) -> bool:
        """中键，或空格状态下的左键，优先当作平移手势。"""
        if event.button() == Qt.MouseButton.MiddleButton:
            return True
        return (event.button() == Qt.MouseButton.LeftButton
                and self._space_held)

    # ---------- 几何提交 ----------

    def emit_geometry(self, item: BoxItem) -> None:
        geom = item.geometry()
        if geom == item.source:
            return
        self.box_geometry_changed.emit(item.box_id, *geom)

    # ---------- 鼠标 / 键盘 ----------

    def mousePressEvent(self, event) -> None:
        # 平移手势最优先：即使落在人脸框上、即使正在补框模式，也只平移不误操作
        if self._pan_gesture(event):
            self._panning = True
            self._pan_start = event.position().toPoint()
            self._update_cursor()  # 张手 → 握拳
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._mode == self.MODE_ADD:
            self._add_start = self.mapToScene(event.position().toPoint())
            pen = QPen(COLOR_SELECTED)
            pen.setCosmetic(True)
            self._rubber = self._scene.addRect(
                QRectF(self._add_start, self._add_start), pen)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self.itemAt(event.position().toPoint())
            # itemAt 会返回不接受鼠标的纯视觉子项。点姓名标签等价于点它所属的框：
            # 选中该框并通知主窗口联动名单；press/release 仍要成对吞掉，
            # 否则 release 时被当成"点了空白"，误清掉框的选中态
            if isinstance(hit, _NameTagItem):
                self._tag_pressed = True
                owner = hit.parentItem()
                if isinstance(owner, BoxItem):
                    self.set_selected(owner.box_id)
                    self.box_clicked.emit(owner.box_id)
                return
            # 照片本身（QGraphicsPixmapItem）也算「空白」：此前只判 hit is None，
            # 导致照片区域内 itemAt 永远命中 pixmap、放大后根本无法平移
            if hit is None or hit is self._pixmap_item:
                self._panning = True
                self._pan_start = event.position().toPoint()
                self._update_cursor()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._panning:
            current = event.position().toPoint()
            delta = current - self._pan_start
            self._pan_start = current
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y())
            return
        if self._rubber is not None and self._add_start is not None:
            rect = QRectF(self._add_start,
                          self.mapToScene(event.position().toPoint())).normalized()
            self._rubber.setRect(rect)
            return
        super().mouseMoveEvent(event)
        hit = self.itemAt(event.position().toPoint())
        self._hover_box = (hit is not None and hit is not self._pixmap_item
                           and not isinstance(hit, (_NameTagItem, _HandleItem)))
        self._update_cursor()

    def mouseReleaseEvent(self, event) -> None:
        if self._tag_pressed:
            # 与标签上的 press 成对吞掉，避免 release 时误判为"点了空白"而清选中
            self._tag_pressed = False
            return
        if self._panning:
            self._panning = False
            self._update_cursor()
            return
        if self._rubber is not None:
            rect = self._rubber.rect().intersected(self._scene.sceneRect())
            self._scene.removeItem(self._rubber)
            self._rubber = None
            if (rect.width() >= MIN_BOX_SIZE
                    and rect.height() >= MIN_BOX_SIZE):
                self.box_add_requested.emit(
                    round(rect.x()), round(rect.y()),
                    round(rect.width()), round(rect.height()))
            return
        super().mouseReleaseEvent(event)
        selected = [item for item in self._box_items if item.isSelected()]
        box_id = selected[0].box_id if selected else ""
        if box_id != (self._selected_id or ""):
            self._selected_id = box_id or None
            self.box_clicked.emit(box_id)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            self._update_cursor()  # 临时抓手
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._selected_id:
                self.box_delete_requested.emit(self._selected_id)
                return
        if event.key() == Qt.Key.Key_Escape:
            if self._mode == self.MODE_ADD:
                self.set_mode(self.MODE_SELECT)
                self.mode_changed.emit(self.MODE_SELECT)
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self._space_held = False
            self._update_cursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)
        if self.can_pan() and not self._pan_hint_shown:
            # 一次性的可发现性提示，替代占用工具栏的模式按钮
            self._pan_hint_shown = True
            self.pan_hint.emit(
                "照片已放大：按住左键拖动可平移；人脸框上请按住空格或点中键拖动")
        self._update_cursor()

    # ---------- 名单拖拽落框 ----------

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(PERSON_MIME):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(PERSON_MIME):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        if not mime.hasFormat(PERSON_MIME):
            super().dropEvent(event)
            return
        raw = mime.data(PERSON_MIME)
        person_id = bytes(raw).decode("utf-8") if isinstance(raw, QByteArray) \
            else str(raw)
        scene_pos = self.mapToScene(event.position().toPoint())
        target = next((item for item in self._scene.items(scene_pos)
                       if isinstance(item, BoxItem)), None)
        if target is None:
            target = next((item for item in self._box_items
                           if item.box_id == self._selected_id), None)
        if target is not None:
            self.set_selected(target.box_id)
            self.name_dropped.emit(target.box_id, person_id)
        event.acceptProposedAction()

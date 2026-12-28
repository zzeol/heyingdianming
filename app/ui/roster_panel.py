"""名单面板（M2 + 双向联动）：点选 / 拖拽关联、已用置灰、临时新增、改名与删除。

对应决策：
- 分支 4③：点框 + 名单点选/拖拽关联，可撤销改绑清空；不做批量录入与自动排序填充
- 分支 5③：名单与照片不强制一一对应，允许剩余姓名不用、允许临时新增姓名
- 分支 2⑤：同名用编号区分、姓名原样显示、不做昵称与职务映射

双向联动（后续需求）：点已标记的姓名会在照片上选中对应框，点照片上的
姓名标签/框会让名单选中同一人，两边始终一一对应；尚未使用的姓名仍是
「关联到当前选中框」，要把已用姓名改绑到别的框请用拖拽（显式动作，
避免单击误改绑）。

名单纠错：打错字可在选中后点「改名」/「删除」、右键菜单，或按 F2 / Delete。
刻意不用双击改名——单击本就承担「定位 / 关联」，双击会造成两次触发。
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLabel, QListWidget, QMenu, QPushButton,
    QVBoxLayout, QWidget,
)

from .drag import PERSON_MIME


class _RosterList(QListWidget):
    """拖拽时把姓名 id 塞进自定义 MIME，避免依赖默认 text/plain 文本。"""

    rename_key = Signal()
    delete_key = Signal()

    def mimeData(self, items):
        mime = super().mimeData(items)
        if items:
            person_id = str(items[0].data(Qt.ItemDataRole.UserRole) or "")
            mime.setData(PERSON_MIME, QByteArray(person_id.encode("utf-8")))
        return mime

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F2:
            self.rename_key.emit()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_key.emit()
            return
        super().keyPressEvent(event)


class RosterPanel(QWidget):
    name_selected = Signal(str)          # person id：点选定位（已标记）/ 关联（未用）
    add_person_requested = Signal(str)  # 临时新增姓名
    rename_person_requested = Signal(str)
    remove_person_requested = Signal(str)
    toggle_names_requested = Signal()   # 隐藏/显示照片上的姓名与框，方便查看原图

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("名单")
        self.title.setStyleSheet("font-weight:600;")
        self.toggle_names_button = QPushButton("隐藏姓名")
        self.toggle_names_button.setCheckable(True)
        # 显式指定各状态前景/背景色：可勾选按钮在 Windows 主题下会变蓝底，
        # 若未写明 color 则文字仍为系统黑色，造成深蓝底黑字看不清。
        self.toggle_names_button.setStyleSheet(
            "QPushButton {"
            "  font-size:12px; font-weight:600; padding:4px 10px;"
            "  border-radius:6px; border:1px solid #0066FF;"
            "  background-color:#FFFFFF; color:#0052CC;"
            "}"
            "QPushButton:hover { background-color:#E8F1FF; }"
            "QPushButton:pressed { background-color:#D6E6FF; }"
            "QPushButton:checked { background-color:#0052CC; color:#FFFFFF;"
            "  border:1px solid #0044AA; }"
            "QPushButton:checked:hover { background-color:#0044AA; }"
            "QPushButton:checked:pressed { background-color:#003888; }"
        )
        self.toggle_names_button.setToolTip(
            "隐藏/显示照片上的姓名标签与人脸框，方便查看原图（不影响导出）")
        self.toggle_names_button.clicked.connect(self.toggle_names_requested.emit)
        header.addWidget(self.title, 1)
        header.addWidget(self.toggle_names_button)
        self.hint = QLabel(
            "本张照片的名单\n"
            "点已标记姓名 → 照片自动选中对应框\n"
            "点框或姓名标签 → 名单选中同一人\n"
            "未用姓名：先点框再点姓名；改绑请拖到框上\n"
            "选中姓名可改名 / 删除（右键或 F2 / Delete）")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#4B5563;font-size:12px;")
        self.list_widget = _RosterList()
        self.list_widget.setDragEnabled(True)
        self.list_widget.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        self.list_widget.currentItemChanged.connect(self._on_current_changed)
        self.list_widget.customContextMenuRequested.connect(self._on_context_menu)
        self.list_widget.rename_key.connect(self._emit_rename)
        self.list_widget.delete_key.connect(self._emit_remove)

        self.add_button = QPushButton("+ 临时新增姓名")
        self.add_button.clicked.connect(self._on_add_person)
        self.rename_button = QPushButton("改名")
        self.rename_button.setToolTip("修改选中姓名（F2）；已关联的框会自动显示新名字")
        self.rename_button.clicked.connect(self._emit_rename)
        self.remove_button = QPushButton("删除")
        self.remove_button.setToolTip("从名单中删除选中姓名（Delete）；已关联的框会变回未标注")
        self.remove_button.clicked.connect(self._emit_remove)
        edit_row = QHBoxLayout()
        edit_row.setContentsMargins(0, 0, 0, 0)
        edit_row.addWidget(self.rename_button)
        edit_row.addWidget(self.remove_button)
        self.summary = QLabel("共 0 人")
        layout.addLayout(header)
        layout.addWidget(self.hint)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.add_button)
        layout.addLayout(edit_row)
        layout.addWidget(self.summary)
        self.setMaximumWidth(260)
        self._current_name_id: str | None = None
        self._selected_person_id: str | None = None
        self._update_edit_buttons()

    # ---------- 交互 ----------

    def _on_item_clicked(self, item) -> None:
        person_id = item.data(Qt.ItemDataRole.UserRole)
        if person_id:
            self.name_selected.emit(str(person_id))

    def _on_current_changed(self, current, _previous) -> None:
        self._selected_person_id = (str(current.data(Qt.ItemDataRole.UserRole))
                                    if current is not None else None)
        self._update_edit_buttons()

    def _on_add_person(self) -> None:
        text, ok = QInputDialog.getText(self, "临时新增姓名", "姓名：")
        if ok and text.strip():
            self.add_person_requested.emit(text.strip())

    def _emit_rename(self) -> None:
        if self._selected_person_id:
            self.rename_person_requested.emit(self._selected_person_id)

    def _emit_remove(self) -> None:
        if self._selected_person_id:
            self.remove_person_requested.emit(self._selected_person_id)

    def _on_context_menu(self, pos: QPoint) -> None:
        item = self.list_widget.itemAt(pos)
        if item is not None:
            self.list_widget.setCurrentItem(item)
        if self._selected_person_id is None:
            return
        menu = QMenu(self)
        rename = menu.addAction("修改姓名…（F2）")
        remove = menu.addAction("删除姓名…（Delete）")
        chosen = menu.exec(self.list_widget.mapToGlobal(pos))
        if chosen is rename:
            self._emit_rename()
        elif chosen is remove:
            self._emit_remove()

    # ---------- 视图 ----------

    def set_roster(self, people: list, used_ids: set[str] | None = None,
                   current_name_id: str | None = None) -> None:
        """已用姓名置灰但仍可点选（定位到对应框，改绑走拖拽）；当前框关联项加粗高亮。

        重建列表后恢复选中项，避免改名/删除刷新时丢失选中态、连改几人要反复点。
        """
        used = used_ids or set()
        self._current_name_id = current_name_id
        selected_row = -1
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for position, person in enumerate(people):
            self.list_widget.addItem(person.name)
            item = self.list_widget.item(self.list_widget.count() - 1)
            item.setData(Qt.ItemDataRole.UserRole, person.id)
            if person.id in used:
                item.setForeground(Qt.GlobalColor.gray)
                item.setToolTip("已用（点选可定位到对应框；改绑请拖到框上）")
            if person.id == current_name_id:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            if person.id == self._selected_person_id:
                selected_row = position
        if selected_row >= 0:
            self.list_widget.setCurrentRow(selected_row)
        else:
            self._selected_person_id = None
        self.list_widget.blockSignals(False)
        used_count = sum(1 for person in people if person.id in used)
        self.summary.setText(f"共 {len(people)} 人 ｜ 已用 {used_count}")
        self._update_edit_buttons()

    def set_current_name(self, name_id: str | None) -> None:
        """仅切换高亮，不重建列表（避免打断拖拽）。"""
        self._current_name_id = name_id
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            font = item.font()
            font.setBold(item.data(Qt.ItemDataRole.UserRole) == name_id)
            item.setFont(font)

    def select_person(self, name_id: str | None) -> None:
        """外部（画布联动）按 person id 同步选中行；不发 name_selected，避免回环。

        name_id 为 None 时清空选中，保证「照片上没选标记 → 名单也不选」的一一对应。
        """
        row = -1
        if name_id:
            for index in range(self.list_widget.count()):
                if self.list_widget.item(index).data(Qt.ItemDataRole.UserRole) == name_id:
                    row = index
                    break
        self.list_widget.blockSignals(True)
        self.list_widget.setCurrentRow(row)
        self.list_widget.blockSignals(False)
        self._selected_person_id = name_id if row >= 0 else None
        self._update_edit_buttons()

    def selected_person(self) -> str | None:
        return self._selected_person_id

    def set_actions_enabled(self, enabled: bool) -> None:
        self.list_widget.setEnabled(enabled)
        self.add_button.setEnabled(enabled)
        self._update_edit_buttons()

    def set_names_visible(self, visible: bool) -> None:
        """同步「隐藏/显示姓名」切换按钮的文字与勾选态。"""
        self.toggle_names_button.setChecked(not visible)
        self.toggle_names_button.setText("隐藏姓名" if visible else "显示姓名")

    def names_visible(self) -> bool:
        return not self.toggle_names_button.isChecked()

    def _update_edit_buttons(self) -> None:
        enabled = (self.list_widget.isEnabled()
                   and self._selected_person_id is not None)
        self.rename_button.setEnabled(enabled)
        self.remove_button.setEnabled(enabled)

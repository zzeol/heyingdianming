"""主窗口（M3）。

一步流程：点「选择文件夹」选放合影的文件夹 —— 有 project.json 就续标，
没有就地新建、自动导入顶层合影（活动名默认文件夹名，不弹输入框）。
每张照片一份单独名单（导入/改名/删除只作用于当前照片）、变更后自动保存 project.json。
M2 范围：点框 + 名单点选/拖拽关联、撤销改绑清空、框的手动增删拖缩放。
M3 范围：导出标注图（一次提醒、不阻断）、可复制未认出清单、
可选 CSV 核对表、征得同意提示。
零联网：本文件及全部核心层无任何网络请求调用。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QUndoStack
from PySide6.QtWidgets import (
    QFileDialog, QInputDialog, QLabel, QListWidget, QMainWindow, QMessageBox,
    QSplitter, QStatusBar, QToolBar,
)

from ..core.commands import (
    AddBoxCommand, AssignNameCommand, MoveResizeBoxCommand, RemoveBoxCommand,
    RemovePersonCommand, RenamePersonCommand, ReplaceBoxesCommand,
)
from ..core.detect import FaceDetector, detect_logged
from ..core.example import (
    apply_example_to_matching_photos, ensure_example_project,
    is_seedable_folder, seed_example,
)
from ..core.export import (
    export_project, needs_reminder, reminder_text,
)
from ..core.log import attach_project_log, detach_project_log, get_logger
from ..core.project import Project, clear_project, transfer_names
from ..core.roster import parse_roster
from ..version import APP_NAME, AUTHOR, WINDOW_TITLE, version_tag
from .app_icon import window_icon
from .canvas import Canvas
from .export_dialog import ExportResultDialog
from .roster_panel import RosterPanel

IMAGE_FILTER = "图片 (*.jpg *.jpeg *.png *.bmp *.webp)"
ROSTER_FILTER = "名单 (*.xlsx *.csv *.txt)"


class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(window_icon())
        self.resize(1200, 760)
        self.project: Project | None = None
        self.detector: FaceDetector | None = None
        # 不设 Qt parent：由 Python 独占所有权，避免窗口销毁后 C++ 对象先失效、
        # 而信号槽仍持有 Python 引用导致悬空 wrapper
        self.undo_stack = QUndoStack()
        self.undo_stack.setUndoLimit(200)
        self._selected_box_id: str | None = None
        self._build_ui()
        self._refresh()

    # ---------- 界面 ----------

    def _build_ui(self) -> None:
        toolbar = QToolBar("主工具栏")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.act_folder = QAction("选择文件夹", self)
        self.act_folder.setToolTip(
            "选放合影的文件夹：空文件夹会自动写入内置示例；有标注数据就续标，有照片就直接导入")
        self.act_photos = QAction("导入照片", self)
        self.act_roster = QAction("导入名单", self)
        self.act_paste = QAction("粘贴名单", self)
        self.act_detect = QAction("重新检测", self)
        self.act_export = QAction("导出标注图", self)
        self.act_csv = QAction("同时导出 CSV 核对表", self)
        self.act_csv.setCheckable(True)
        self.act_clear_data = QAction("清除标注数据", self)
        self.act_clear_data.setToolTip("只删软件生成的 project.json、photos/、logs/、导出结果/，保留原图")
        self.act_undo = QAction("撤销", self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_redo = QAction("重做", self)
        self.act_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.act_add_box = QAction("补框", self)
        self.act_add_box.setCheckable(True)
        self.act_del_box = QAction("删框", self)
        self.act_clear = QAction("清空关联", self)
        self.act_about = QAction("关于", self)
        for action in (self.act_folder, self.act_photos,
                       self.act_roster, self.act_paste, self.act_detect,
                       self.act_export, self.act_csv, self.act_clear_data):
            toolbar.addAction(action)
        toolbar.addSeparator()
        for action in (self.act_add_box, self.act_del_box, self.act_clear,
                       self.act_undo, self.act_redo):
            toolbar.addAction(action)
        toolbar.addSeparator()
        toolbar.addAction(self.act_about)

        self.act_folder.triggered.connect(self.choose_folder)
        self.act_photos.triggered.connect(self.import_photos)
        self.act_roster.triggered.connect(self.import_roster)
        self.act_paste.triggered.connect(self.paste_roster)
        self.act_detect.triggered.connect(self.redetect)
        self.act_export.triggered.connect(self.export_results)
        self.act_csv.toggled.connect(self.on_csv_toggled)
        self.act_clear_data.triggered.connect(self.clear_project_data)
        self.act_undo.triggered.connect(self.undo_stack.undo)
        self.act_redo.triggered.connect(self.undo_stack.redo)
        self.act_add_box.toggled.connect(self.on_add_box_toggled)
        self.act_del_box.triggered.connect(self.delete_selected_box)
        self.act_clear.triggered.connect(self.clear_association)
        self.act_about.triggered.connect(self.show_about)
        # 不监听 canUndoChanged/canRedoChanged：QUndoStack 析构时也会发信号，
        # 此时 wrapper 已失效。按钮状态由 _on_model_changed → _refresh_views 统一刷新。

        self.photo_list = QListWidget()
        self.photo_list.setMaximumWidth(230)
        self.canvas = Canvas()
        self.roster_panel = RosterPanel()

        self.canvas.box_clicked.connect(self.on_box_clicked)
        self.canvas.box_geometry_changed.connect(self.on_box_geometry_changed)
        self.canvas.box_add_requested.connect(self.on_box_add_requested)
        self.canvas.box_delete_requested.connect(self.on_box_delete_requested)
        self.canvas.name_dropped.connect(self.on_name_dropped)
        self.canvas.mode_changed.connect(self.on_mode_changed)
        self.canvas.pan_hint.connect(
            lambda msg: self.statusBar().showMessage(msg, 6000))
        self.roster_panel.name_selected.connect(self.assign_name)
        self.roster_panel.add_person_requested.connect(self.add_temp_person)
        self.roster_panel.rename_person_requested.connect(self.rename_person)
        self.roster_panel.remove_person_requested.connect(self.remove_person)
        self.roster_panel.toggle_names_requested.connect(self.toggle_names)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.photo_list)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.roster_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        self.setCentralWidget(splitter)

        self.setStatusBar(QStatusBar())
        self.status_label = QLabel("未打开项目")
        self.statusBar().addWidget(self.status_label)
        # 右下角常驻版本号：临时状态提示用 showMessage 覆盖左侧，不会挤掉版本
        self.version_label = QLabel(version_tag())
        self.version_label.setToolTip(f"{APP_NAME} 版本")
        self.statusBar().addPermanentWidget(self.version_label)
        self.photo_list.currentRowChanged.connect(self.on_photo_changed)

    # ---------- 查看原图 ----------

    def toggle_names(self) -> None:
        """右侧「隐藏/显示姓名」按钮：切换姓名标签与人脸框，方便查看原图。"""
        visible = not self.canvas.annotations_visible()
        self.canvas.set_annotations_visible(visible)
        self.roster_panel.set_names_visible(visible)
        self.statusBar().showMessage(
            "已隐藏姓名标签与人脸框，可查看原图；点「显示姓名」恢复" if not visible
            else "已显示姓名标签与人脸框", 4000)

    # ---------- 关于 / 版本 ----------

    @staticmethod
    def about_text() -> str:
        """关于对话框正文（静态文本，便于离线测试且不弹模态框）。"""
        return (f"{APP_NAME}  {version_tag()}\n"
                f"作者：{AUTHOR}\n\n"
                "本地离线运行的集体合影标注工具：定位人脸，由你按名单确认姓名。\n"
                "不自动识别身份、不上传数据、不保存人脸特征向量、无联网与遥测。\n\n"
                "问题反馈时请附上此版本号。")

    def show_about(self) -> None:
        QMessageBox.about(self, f"关于{APP_NAME}", self.about_text())

    # ---------- 检测器 ----------

    def _get_detector(self) -> FaceDetector | None:
        if self.detector is None:
            try:
                self.detector = FaceDetector()
            except (FileNotFoundError, RuntimeError) as exc:
                QMessageBox.warning(self, "检测模型不可用", str(exc))
                return None
        return self.detector

    # ---------- 项目操作 ----------

    def choose_folder(self) -> None:
        """一步流程唯一入口：选放合影的文件夹。"""
        directory = QFileDialog.getExistingDirectory(self, "选择合影文件夹")
        if directory:
            self.open_folder(directory)

    def open_example(self) -> bool:
        """无启动项目时自动打开内置示例（小学毕业照，37 人已标注）。"""
        try:
            project = ensure_example_project()
        except (FileNotFoundError, OSError, ValueError) as exc:
            get_logger().warning("内置示例加载失败：%s", exc)
            return False
        detach_project_log()
        self.project = project
        attach_project_log(project.root)
        self.undo_stack.clear()
        self._refresh()
        self.statusBar().showMessage(
            "当前为内置示例「小学毕业照」（37 人已标注，姓名为演示数据，可改名/删除）；"
            "点「选择文件夹」时，若文件夹里已有这张毕业照或为空文件夹，都会自动套用示例标注", 12000)
        return True

    def open_folder(self, directory: str | Path) -> bool:
        """有 project.json 就续标；空文件夹自动写入内置示例；否则导入顶层合影。

        导入或续标时，若文件夹内的照片包含内置示例那张小学毕业照，
        自动按内容识别并套用 37 人名单与标注（不覆盖已有标注）。
        也可由启动参数直接调用，便于命令行给一个普通照片文件夹。
        """
        root = Path(directory)
        if is_seedable_folder(root):
            try:
                seeded = seed_example(root)
            except (FileNotFoundError, OSError, ValueError) as exc:
                QMessageBox.warning(self, "写入示例失败", str(exc))
                return False
            if seeded is not None:
                detach_project_log()
                self.project = seeded
                attach_project_log(root)
                self.undo_stack.clear()
                self._refresh()
                get_logger().info("空文件夹自动写入内置示例")
                self.statusBar().showMessage(
                    "已自动写入内置示例「小学毕业照」（37 人已标注，演示姓名可改名/删除）；"
                    "可继续导入自己的合影", 10000)
                return True
        try:
            project, created = Project.open_or_create(root)
        except (FileNotFoundError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "无法打开文件夹", str(exc))
            return False
        # 切换项目前释放旧日志句柄，避免 Windows 下文件被占用
        detach_project_log()
        self.project = project
        attach_project_log(root)
        example_applied = 0
        if created:
            # Project.create 保留兼容模式（roster_ids=None = 共享全池），
            # 但一步流程建的项目一律是「每张照片一份名单」，就地初始化后再落盘。
            for photo in project.photos:
                if photo.roster_ids is None:
                    photo.roster_ids = []
            example_applied = apply_example_to_matching_photos(project)
            project.save()
            get_logger().info("就地新建活动项目")
        else:
            example_applied = apply_example_to_matching_photos(project)
            if example_applied:
                project.save()
            get_logger().info("打开活动项目（续标）")
        if example_applied:
            get_logger().info("按内容识别示例毕业照，自动套用标注 %d 张", example_applied)
        self._refresh()
        if example_applied:
            # 放在 _refresh 之后，避免被自动检测的状态栏提示覆盖
            self.statusBar().showMessage(
                f"已识别文件夹中的「小学毕业照」，自动套用 37 人名单与标注"
                f"（共 {example_applied} 张，演示姓名可改名/删除）；"
                "其余照片按原流程导入", 10000)
        elif created:
            # 放在 _refresh 之后，避免被自动检测的状态栏提示覆盖
            self.statusBar().showMessage(
                f"已导入文件夹内 {len(project.photos)} 张合影；"
                "原图保留，副本在 photos/，可继续用「导入照片」追加", 8000)
        return True

    def load_project(self, directory: str | Path) -> bool:
        """打开已有项目（续标）；也可由启动参数直接调用。"""
        try:
            self.project = Project.load(directory)
            attach_project_log(directory)
            get_logger().info("打开活动项目（续标）")
        except (FileNotFoundError, ValueError) as exc:
            QMessageBox.warning(self, "打开失败", str(exc))
            return False
        self._refresh()
        return True

    def clear_project_data(self) -> None:
        """只清除软件生成的内容，用户原图与其它文件一律保留。"""
        if self.project is None:
            return
        answer = QMessageBox.question(
            self, "清除标注数据",
            "将删除此文件夹内由软件生成的内容：project.json、photos/ 照片副本、"
            "logs/ 日志、导出结果/，且不可恢复。\n"
            "文件夹里的原始照片和其它文件都会保留。\n确定继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            clear_project(self.project.root)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "清除失败", str(exc))
            return
        self.project = None
        self.undo_stack.clear()
        self._refresh()

    # ---------- 导入 ----------

    def import_photos(self) -> None:
        if self.project is None:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选择合影照片（可多选）", filter=IMAGE_FILTER)
        if not paths:
            return
        before = len(self.project.photos)
        added = self.project.add_photos(paths)
        # 已是「每张照片一份名单」的项目（含空项目）：新照片从空名单开始，
        # 由用户单独导入。兼容模式（roster_ids=None）才维持共享池语义。
        existing = self.project.photos[:before]
        per_photo = not existing or all(p.roster_ids is not None for p in existing)
        if added and per_photo:
            for photo in self.project.photos[before:]:
                photo.roster_ids = []
        example_applied = (apply_example_to_matching_photos(self.project)
                           if added and per_photo else 0)
        self.project.save()
        self._refresh()
        if example_applied:
            self.statusBar().showMessage(
                "导入的照片中包含内置示例「小学毕业照」，已自动套用 37 人名单与标注", 8000)
        if added == 0:
            QMessageBox.information(self, "导入照片", "没有可导入的图片文件。")

    def import_roster(self) -> None:
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择名单文件（导入到当前照片）", filter=ROSTER_FILTER)
        if not path:
            return
        self._merge_roster(parse_roster(path))

    def paste_roster(self) -> None:
        if self.project is None:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "粘贴名单（导入到当前照片）", "一行一个姓名：")
        if not ok:
            return
        self._merge_roster(parse_roster(text))

    def _merge_roster(self, people) -> None:
        """名单只导入当前照片，不影响其它照片各自的名单。"""
        if self.project is None:
            return
        index = self.photo_list.currentRow()
        added = (self.project.merge_roster_to_photo(index, people)
                 if index >= 0 else self.project.merge_roster(people))
        self.project.save()
        self._refresh_views()
        get_logger().info("名单导入完成，本张照片新增 %d 人", added)

    def add_temp_person(self, name: str) -> None:
        """名单里没这个人时临时补一个姓名；只加到当前照片，不自动关联。"""
        if self.project is None:
            return
        index = self.photo_list.currentRow()
        try:
            if index >= 0:
                self.project.add_person_to_photo(index, name)
            else:
                self.project.add_person(name)
        except ValueError:
            return
        self.project.save()
        self._refresh_views()
        self.statusBar().showMessage("已加入名单，点该姓名即可关联到当前框", 4000)
        get_logger().info("临时新增姓名")

    # ---------- 名单纠错（改名 / 删除） ----------

    def rename_person(self, person_id: str) -> None:
        """名单打错字时改名；已关联的框不变，标签与导出图自动显示新名字。"""
        if self.project is None:
            return
        try:
            _, person = self.project.find_person(person_id)
        except KeyError:
            return
        text, ok = QInputDialog.getText(self, "修改姓名", "姓名：", text=person.name)
        if not ok:
            return
        index = self.photo_list.currentRow()
        try:
            final = self.project.unique_person_name(
                text, exclude_id=person_id,
                photo_index=index if index >= 0 else None)
        except ValueError:
            QMessageBox.warning(self, "修改姓名", "姓名不能为空。")
            return
        if final == person.name:
            return
        self._push(RenamePersonCommand(self.project, person_id, final,
                                       self._on_model_changed))
        if final != " ".join(text.strip().split()):
            self.statusBar().showMessage(
                f"本张照片名单里已有同名，已按约定区分为「{final}」", 5000)
        else:
            self.statusBar().showMessage("姓名已修改，可用「撤销」还原", 4000)
        get_logger().info("名单改名")

    def remove_person(self, person_id: str) -> None:
        """删除误录的姓名；引用它的框变回未标注，二次确认后可撤销。"""
        if self.project is None:
            return
        try:
            _, person = self.project.find_person(person_id)
        except KeyError:
            return
        index = self.photo_list.currentRow()
        if index >= 0:
            refs = sum(1 for box in self.project.photos[index].boxes
                       if box.name_id == person_id)
        else:
            refs = sum(1 for photo in self.project.photos for box in photo.boxes
                       if box.name_id == person_id)
        message = f"确定从本张照片的名单中删除「{person.name}」吗？"
        if refs:
            message += (f"\n\n该姓名在本张照片已关联 {refs} 个人脸框，删除后"
                        "这些框会变回未标注（照片和框都保留）。")
        message += "\n其它照片的名单不受影响。\n\n可用「撤销」还原。"
        answer = QMessageBox.question(
            self, "删除姓名", message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._push(RemovePersonCommand(self.project, person_id,
                                       self._on_model_changed,
                                       photo_index=index if index >= 0 else None))
        self.statusBar().showMessage("姓名已删除，可用「撤销」还原", 4000)
        get_logger().info("名单删除姓名，解除关联 %d 个", refs)

    # ---------- 检测 ----------

    def redetect(self) -> None:
        index = self.photo_list.currentRow()
        if self.project is None or index < 0:
            return
        self._run_detection(index, force=True)

    def _run_detection(self, index: int, force: bool = False) -> None:
        photo = self.project.photos[index]
        if photo.boxes and not force:
            return
        detector = self._get_detector()
        if detector is None:
            return
        try:
            detected = detect_logged(detector, self.project.image_path(photo))
        except (ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "检测失败", str(exc))
            return
        # 保留已由人确认的姓名映射，绝不猜名；整次替换进撤销栈，误点可撤回
        new_boxes, lost = transfer_names(photo.boxes, detected)
        self._push(ReplaceBoxesCommand(self.project, index, new_boxes,
                                       self._on_model_changed))
        if lost:
            self.statusBar().showMessage(
                f"重新检测完成：有 {lost} 个姓名关联因框位置变化未能保留，请重新确认", 6000)
        elif not new_boxes:
            self.statusBar().showMessage(
                "这张照片未检出人脸框，可点「重新检测」重试，或用「补框」手动拖框", 8000)
        get_logger().info("重新检测完成，姓名关联保留 %d 个、未保留 %d 个",
                          sum(1 for box in new_boxes if box.name_id), lost)

    # ---------- 关联与框编辑（M2） ----------

    def _push(self, command) -> None:
        self.undo_stack.push(command)

    def _on_model_changed(self) -> None:
        """命令 redo/undo 后：自动落盘 + 刷新视图（QUndoStack 本身不落盘）。"""
        if self.project is None:
            return
        self.project.save()
        self._refresh_views()

    def on_box_clicked(self, box_id: str) -> None:
        """图片 → 名单：选中框（或姓名标签）时名单选中同一个人。"""
        self._selected_box_id = box_id or None
        self.canvas.set_selected(self._selected_box_id)  # 外部调用也能保证两侧一致
        name_id = self._current_name_id()
        self.roster_panel.set_current_name(name_id)
        self.roster_panel.select_person(name_id)  # 未标注框 / 空白处 → 名单也不选
        self._update_actions()

    def assign_name(self, person_id: str) -> None:
        """点姓名：已标记则定位到对应框，未使用则关联到当前选中的框。

        一一对应优先：已标记姓名不再承担「单击改绑」，避免点名字却把关联换到
        别的框上；需要改绑时把姓名拖到目标框（显式动作，可撤销）。
        """
        if self.project is None or self.photo_list.currentRow() < 0:
            return
        index = self.photo_list.currentRow()
        matched = [box.id for box in self.project.photos[index].boxes
                   if box.name_id == person_id]
        if matched:
            self._focus_person_box(person_id, matched)
            return
        if not self._selected_box_id:
            self.roster_panel.select_person(None)
            self.statusBar().showMessage("请先点选一个人脸框", 3000)
            return
        self._push(AssignNameCommand(self.project, index,
                                     self._selected_box_id, person_id,
                                     self._on_model_changed))

    def _focus_person_box(self, person_id: str, matched: list[str]) -> None:
        """名单 → 图片：选中该姓名对应的框（放大时滚动到可见）并同步两侧选中态。"""
        box_id = matched[0]
        self._selected_box_id = box_id
        self.canvas.focus_box(box_id)
        self.roster_panel.set_current_name(person_id)
        self.roster_panel.select_person(person_id)
        self._update_actions()
        try:
            _, person = self.project.find_person(person_id)
            name = person.name
        except KeyError:
            name = ""
        message = f"已定位到「{name}」的标注框" if name else "已定位到该姓名的标注框"
        if len(matched) > 1:
            message += f"（该姓名关联了 {len(matched)} 个框，已选第 1 个）"
        self.statusBar().showMessage(message, 5000)

    def on_name_dropped(self, box_id: str, person_id: str) -> None:
        if self.project is None or self.photo_list.currentRow() < 0:
            return
        self._selected_box_id = box_id
        self._push(AssignNameCommand(self.project, self.photo_list.currentRow(),
                                     box_id, person_id, self._on_model_changed))

    def clear_association(self) -> None:
        if (self.project is None or not self._selected_box_id
                or self.photo_list.currentRow() < 0):
            return
        self._push(AssignNameCommand(self.project, self.photo_list.currentRow(),
                                     self._selected_box_id, None,
                                     self._on_model_changed))

    def on_box_geometry_changed(self, box_id: str, x: int, y: int,
                                w: int, h: int) -> None:
        if self.project is None or self.photo_list.currentRow() < 0:
            return
        self._push(MoveResizeBoxCommand(self.project, self.photo_list.currentRow(),
                                        box_id, x, y, w, h,
                                        self._on_model_changed))

    def on_box_add_requested(self, x: int, y: int, w: int, h: int) -> None:
        if self.project is None or self.photo_list.currentRow() < 0:
            return
        self._push(AddBoxCommand(self.project, self.photo_list.currentRow(),
                                 x, y, w, h, self._on_model_changed))
        get_logger().info("手动补框")

    def on_box_delete_requested(self, box_id: str) -> None:
        if self.project is None or self.photo_list.currentRow() < 0:
            return
        if self._selected_box_id == box_id:
            self._selected_box_id = None
        self._push(RemoveBoxCommand(self.project, self.photo_list.currentRow(),
                                    box_id, self._on_model_changed))
        get_logger().info("手动删框")

    def delete_selected_box(self) -> None:
        if self._selected_box_id:
            self.on_box_delete_requested(self._selected_box_id)

    def on_add_box_toggled(self, checked: bool) -> None:
        self.canvas.set_mode(Canvas.MODE_ADD if checked else Canvas.MODE_SELECT)
        if checked:
            self.statusBar().showMessage("补框模式：在画面上拖出一个矩形，Esc 退出", 5000)

    def on_mode_changed(self, mode: str) -> None:
        self.act_add_box.setChecked(mode == Canvas.MODE_ADD)

    # ---------- 导出（M3） ----------

    def on_csv_toggled(self, checked: bool) -> None:
        """CSV 核对表是可选产物，勾选状态随项目落盘。"""
        if self.project is None:
            return
        self.project.export_settings["csv_checklist"] = bool(checked)
        self.project.save()

    def export_results(self) -> None:
        """导出流程：只提醒一次 → 产出 → 展示可复制清单与征得同意提示。"""
        if self.project is None:
            return
        _labeled, unlabeled, remaining = self.project.counts()
        if needs_reminder(unlabeled, remaining):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle("导出前提醒")
            box.setText(reminder_text(unlabeled, remaining))
            box.setInformativeText("可以继续导出，未标注的框会保留但不写姓名。")
            go = box.addButton("继续导出", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("返回补标", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(go)
            box.exec()
            if box.clickedButton() is not go:
                return
        try:
            report = export_project(
                self.project, csv_checklist=self.act_csv.isChecked())
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        ExportResultDialog(report, self).exec()

    # ---------- 显示 ----------

    def on_photo_changed(self, index: int) -> None:
        # 撤销栈只在当前照片/会话内有效，切照片即清空，避免撤销作用于看不到的照片
        self.undo_stack.clear()
        self._selected_box_id = None
        self.canvas.set_selected(None)
        if self.project is None or index < 0:
            self._refresh_views()
            return
        self._show_current_photo()  # 先加载当前照片，再检测，避免框刷到上一张的画布上
        if not self.project.photos[index].boxes:
            self._run_detection(index)

    def _show_current_photo(self) -> None:
        index = self.photo_list.currentRow()
        if self.project is None or index < 0:
            return
        photo = self.project.photos[index]
        if not self.canvas.load_image(str(self.project.image_path(photo))):
            QMessageBox.warning(self, "无法打开", "照片文件缺失或格式不支持。")
            return
        self._refresh_views()

    def _used_ids(self) -> set[str]:
        """名单置灰只看当前照片的框：每份名单独立，不跨照片占用。"""
        if self.project is None or self.photo_list.currentRow() < 0:
            return set()
        return {box.name_id
                for box in self.project.photos[self.photo_list.currentRow()].boxes
                if box.name_id}

    def _current_name_id(self) -> str | None:
        if self.project is None or not self._selected_box_id:
            return None
        index = self.photo_list.currentRow()
        if index < 0 or index >= len(self.project.photos):
            return None
        try:
            _, box = self.project.find_box(index, self._selected_box_id)
        except KeyError:
            return None
        return box.name_id

    def _update_status(self) -> None:
        if self.project is None:
            self.status_label.setText("未打开项目")
            return
        labeled, unlabeled, remaining = self.project.counts()
        self.status_label.setText(
            f"{self.project.activity_name} ｜ 照片 {len(self.project.photos)} 张 ｜ "
            f"已标 {labeled} / 未标 {unlabeled} / 名单剩余 {remaining}"
        )

    def _update_actions(self) -> None:
        has_project = self.project is not None
        has_photo = has_project and self.photo_list.currentRow() >= 0
        for action in (self.act_photos, self.act_roster, self.act_paste,
                       self.act_detect,                        self.act_export, self.act_csv,
                       self.act_clear_data):
            action.setEnabled(has_project)
        self.act_export.setEnabled(bool(has_project and self.project.photos))
        self.act_undo.setEnabled(self.undo_stack.canUndo())
        self.act_redo.setEnabled(self.undo_stack.canRedo())
        self.act_add_box.setEnabled(bool(has_photo))
        self.act_del_box.setEnabled(bool(has_photo and self._selected_box_id))
        self.act_clear.setEnabled(bool(has_photo and self._current_name_id()))
        if not has_photo and self.act_add_box.isChecked():
            self.act_add_box.setChecked(False)

    def _refresh_views(self) -> None:
        """局部刷新：不重建照片列表，避免触发检测或清撤销栈。"""
        index = self.photo_list.currentRow()
        if (self.project is not None and 0 <= index < len(self.project.photos)
                and self.canvas._pixmap_item is not None):
            names = {person.id: person.name
                     for person in self.project.photo_roster(index)}
            self.canvas.set_boxes([box.to_dict()
                                   for box in self.project.photos[index].boxes],
                                  names)
            self.canvas.set_selected(self._selected_box_id)
        # 名单面板只显示当前照片那一份名单
        people = (self.project.photo_roster(index) if
                  (self.project is not None
                   and 0 <= index < len(self.project.photos)) else [])
        self.roster_panel.set_roster(people, self._used_ids(),
                                     self._current_name_id())
        # 撤销/改名/删除/切照片重建列表后，仍以当前框为准恢复一一对应
        self.roster_panel.select_person(self._current_name_id())
        self.roster_panel.set_actions_enabled(self.project is not None)
        self._update_status()
        self._update_actions()

    def _refresh(self) -> None:
        self.undo_stack.clear()
        self._selected_box_id = None
        # 同步 CSV 勾选状态，但不触发 toggled（避免无谓落盘）
        self.act_csv.blockSignals(True)
        self.act_csv.setChecked(bool(
            self.project and self.project.export_settings.get("csv_checklist")))
        self.act_csv.blockSignals(False)
        self.photo_list.blockSignals(True)
        self.photo_list.clear()
        if self.project:
            for photo in self.project.photos:
                self.photo_list.addItem(Path(photo.file).name)
            if self.project.photos:
                self.photo_list.setCurrentRow(0)
        self.photo_list.blockSignals(False)

        if self.project is not None and self.project.photos:
            self.on_photo_changed(self.photo_list.currentRow())
        else:
            self.canvas.clear()
            self._refresh_views()

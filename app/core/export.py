"""导出流程（M3 / 方案 6.4）。

对应决策：
- 分支 5⑤：有未标注框或名单剩余时，导出只弹一次提醒、不阻断不强制标完
- 分支 4④：导出时可复制的未认出清单
- 分支 4⑤：可选导出 CSV 核对表（照片名、框序号、姓名、是否已确认）
- 分支 6⑤：不加水印不脱敏，仅给一句「转发前请征得本人同意」提示
- 分支 4①：标注图另存不覆盖原图

本模块只做纯逻辑与文件产出；提醒弹窗与结果展示由 UI 层负责。
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .log import get_logger
from .project import Project
from .render import EXPORT_DIR_NAME, render_annotated_image

CONSENT_NOTICE = "此图含姓名信息，转发前请确认已征得本人同意"
CSV_HEADERS = ("照片名", "框序号", "姓名", "是否已确认")
CSV_NAME = "核对表.csv"


@dataclass
class ExportReport:
    image_paths: list[Path]
    csv_path: Path | None
    checklist: str
    counts: tuple[int, int, int]          # 已标 / 未标 / 名单剩余
    notice: str = CONSENT_NOTICE

    @property
    def directory(self) -> Path | None:
        return self.image_paths[0].parent if self.image_paths else None


def needs_reminder(unlabeled: int, remaining: int) -> bool:
    """是否需要在导出前提醒一次（UI 只能调用一次本判定对应的弹窗）。"""
    return unlabeled > 0 or remaining > 0


def reminder_text(unlabeled: int, remaining: int) -> str:
    return (f"还有 {unlabeled} 张脸未标注、名单剩余 {remaining} 人。\n"
            "未标注的框会保留但不写姓名，仍可继续导出。")


def unrecognized_checklist(project: Project) -> str:
    """可复制的未认出清单：逐张照片列出未标注的框序号 + 本张照片名单剩余姓名。"""
    _labeled, unlabeled, remaining = project.counts()
    lines = [f"未认出清单（共 {unlabeled} 张脸）"]
    if unlabeled == 0:
        lines.append("全部人脸已标注。")
    else:
        for photo in project.photos:
            pending = [str(index) for index, box in enumerate(photo.boxes, start=1)
                       if not box.name_id]
            if pending:
                lines.append(f"{Path(photo.file).name}：第 {'、'.join(pending)} 个框")
    if remaining:
        # 每张照片一份名单，剩余姓名也按照片分别列出，避免张冠李戴
        for photo in project.photos:
            used = {box.name_id for box in photo.boxes if box.name_id}
            names = [person.name for person in project.roster_for(photo)
                     if person.id not in used]
            if names:
                lines.append(f"{Path(photo.file).name} 名单剩余 {len(names)} 人："
                             f"{'、'.join(names)}")
    else:
        lines.append("名单无剩余。")
    return "\n".join(lines)


def write_csv_checklist(project: Project,
                        path: str | Path | None = None) -> Path:
    """导出 CSV 核对表；UTF-8 BOM 便于 Windows Excel 直接打开不乱码。"""
    destination = Path(path) if path else project.root / EXPORT_DIR_NAME / CSV_NAME
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADERS)
        for photo in project.photos:
            name = Path(photo.file).name
            # 每张照片用自己的名单查姓名，绝不串到别张照片的名单
            lookup = {person.id: person.name
                      for person in project.roster_for(photo)}
            for index, box in enumerate(photo.boxes, start=1):
                person = lookup.get(box.name_id or "", "")
                writer.writerow((name, index, person, "是" if person else "否"))
    return destination


def export_project(project: Project, csv_checklist: bool = False) -> ExportReport:
    """编排导出：逐张照片生成标注图、可选 CSV、生成未认出清单。"""
    counts = project.counts()
    images = [render_annotated_image(project, photo)
              for photo in project.photos]
    csv_path = write_csv_checklist(project) if csv_checklist else None
    report = ExportReport(
        image_paths=images,
        csv_path=csv_path,
        checklist=unrecognized_checklist(project),
        counts=counts,
    )
    # 日志不含照片内容与姓名
    get_logger().info("导出完成，生成标注图 %d 张、CSV %s",
                      len(images), "是" if csv_path else "否")
    return report

"""导出静态标注图（M3 / 方案 6.2）。

对应决策：
- 分支 4①：导出静态标注图，另存新文件不覆盖原图，保持原图分辨率
- 分支 4②：框下方底色短标签，字号随框宽自适应，就近避让（姓名贴本人）
  并在错位时画引导线，不显示编号与置信度，未认出的框留空不写「未知」
- 分支 4④：未标注框用虚线区分，保留但无姓名
- 分支 6⑤：不自动脱敏、不加水印、不打码

字体用 Windows 系统自带中文字体（不随包分发字体，规避再分发许可）。
标签避让与界面画布共用 `core.layout.plan_tag_layout`。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .layout import Rect, plan_tag_layout, tag_overlap_count
from .project import Box, Photo, Project

COLOR_LABELED = (47, 111, 237)
COLOR_UNLABELED = (232, 84, 31)
COLOR_WHITE = (255, 255, 255)

# 目标仅 Windows，系统必有中文字体；不随包分发
FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msyhbd.ttc"),  # 微软雅黑 Bold
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
)

MIN_FONT = 12
MAX_FONT = 32
FONT_RATIO = 0.28          # 方案 6.2：clamp(框宽 × 0.28, 12, 32)
EXPORT_DIR_NAME = "导出结果"
OUTPUT_SUFFIX = "_已标注.jpg"

_font_cache: dict[int, ImageFont.FreeTypeFont] = {}


def load_font(size: int) -> ImageFont.FreeTypeFont:
    """按字号加载 Windows 系统自带中文字体（带缓存）。"""
    size = max(1, int(size))
    if size not in _font_cache:
        for candidate in FONT_CANDIDATES:
            if candidate.is_file():
                _font_cache[size] = ImageFont.truetype(str(candidate), size)
                break
        else:
            raise RuntimeError("未找到 Windows 系统中文字体（msyh.ttc / simhei.ttf）")
    return _font_cache[size]


def font_size_for(box_width: int | float) -> int:
    """字号随框宽自适应；人多框小时自动缩小。"""
    return int(max(MIN_FONT, min(MAX_FONT, round(box_width * FONT_RATIO))))


def measure_tag(name: str, size: int) -> tuple[float, float]:
    """用 Pillow 量出标签底色矩形的宽高（含内边距）。"""
    font = load_font(size)
    box = font.getbbox(name)
    pad_x, pad_y = size * 0.34, size * 0.20
    return (box[2] - box[0] + 2 * pad_x,
            box[3] - box[1] + 2 * pad_y)


@dataclass
class TagSpec:
    box: Box
    name: str
    size: int
    rect: Rect                  # 初始标签矩形（框下方居中）
    face: Rect                  # 对应人脸框矩形

    def remeasure(self, size: int) -> None:
        self.size = size
        width, height = measure_tag(self.name, size)
        x = self.face[0] + (self.face[2] - width) / 2
        self.rect = (x, self.face[1] + self.face[3] + 2, width, height)


def build_tags(photo: Photo, lookup: dict[str, str]) -> list[TagSpec]:
    """只为已标注框建标签；姓名原样显示，不写编号/置信度/「未知」。"""
    specs: list[TagSpec] = []
    for box in photo.boxes:
        name = lookup.get(box.name_id or "")
        if not name:
            continue
        face = (box.x, box.y, box.w, box.h)
        spec = TagSpec(box=box, name=name, size=0, rect=(0, 0, 0, 0),
                       face=face)
        spec.remeasure(font_size_for(box.w))
        specs.append(spec)
    # 与界面画布一致：按框从上到下依次布局
    specs.sort(key=lambda spec: (spec.face[1], spec.face[0]))
    return specs


def layout_tags(specs: list[TagSpec], faces: list[Rect],
                bounds: Rect) -> list[Rect]:
    """避让布局；标签互相重叠时整体缩小字号重试（方案 6.2 的「仍冲突则缩小字号」）。

    与界面画布一致启用就近优先：姓名必须贴着本人，压到旁人脸可接受，
    所以用 tag_overlap_count 评估，不把"压脸"当成缩字号的理由。
    """
    if not specs:
        return []
    best: tuple[int, list[Rect]] | None = None
    for factor in (1.0, 0.85, 0.72):
        if factor != 1.0:
            for spec in specs:
                spec.remeasure(max(MIN_FONT, int(spec.size * factor)))
        placed = plan_tag_layout([(spec.rect, spec.face) for spec in specs],
                                 faces, bounds, prefer_near=True)
        overlaps = tag_overlap_count(placed)
        if best is None or overlaps < best[0]:
            best = (overlaps, placed)
        if overlaps == 0:
            break
    return best[1] if best else []


def _to_rgb(image: Image.Image) -> Image.Image:
    """统一成 RGB；透明区域垫白底，避免转 JPEG 后变黑。"""
    if image.mode in ("RGBA", "LA") or (image.mode == "P"
                                        and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, COLOR_WHITE)
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    return image.convert("RGB")


def _dashed_rect(draw: ImageDraw.ImageDraw, rect: tuple[int, int, int, int],
                 color: tuple[int, int, int], width: int) -> None:
    """未标注框画虚线（Pillow 无原生 dash，按段长手画四边）。"""
    left, top, right, bottom = rect
    dash = max(4, width * 4)
    gap = max(3, width * 2)
    period = dash + gap

    def segments(start: int, end: int):
        position = start
        while position < end:
            yield position, min(position + dash, end)
            position += period

    for x0, x1 in segments(left, right):
        draw.line((x0, top, x1, top), fill=color, width=width)
        draw.line((x0, bottom, x1, bottom), fill=color, width=width)
    for y0, y1 in segments(top, bottom):
        draw.line((left, y0, left, y1), fill=color, width=width)
        draw.line((right, y0, right, y1), fill=color, width=width)


def default_output_path(project: Project, photo: Photo) -> Path:
    """另存到项目文件夹下「导出结果/」，绝不指向 photos/ 里的原图。"""
    stem = Path(photo.file).stem
    return project.root / EXPORT_DIR_NAME / f"{stem}{OUTPUT_SUFFIX}"


def render_annotated_image(project: Project, photo: Photo,
                           output_path: str | Path | None = None) -> Path:
    """渲染一张静态标注图并另存；返回输出路径。保持原图分辨率。"""
    source = project.image_path(photo)
    with Image.open(source) as opened:
        image = _to_rgb(opened)
    width_px, height_px = image.size
    bounds: Rect = (0, 0, width_px, height_px)
    draw = ImageDraw.Draw(image)
    faces: list[Rect] = [(box.x, box.y, box.w, box.h) for box in photo.boxes]
    line_width = max(1, round(min(width_px, height_px) / 450))

    # 先画框：已标注蓝色细实线，未标注橙色虚线（保留但不写姓名）
    for box in photo.boxes:
        rect = (box.x, box.y, box.x + box.w, box.y + box.h)
        if box.name_id:
            draw.rectangle(rect, outline=COLOR_LABELED, width=line_width)
        else:
            _dashed_rect(draw, rect, COLOR_UNLABELED, line_width)

    # 再画标签：蓝底白字圆角短标签，字号自适应 + 就近避让（姓名贴着本人）
    lookup = {person.id: person.name for person in project.roster_for(photo)}
    specs = build_tags(photo, lookup)
    placed = layout_tags(specs, faces, bounds)
    leader_w = max(1, line_width // 2)
    for spec, tag in zip(specs, placed):
        x, y, tag_w, tag_h = tag
        # 小幅错位时画引导线连回本人框底，静态成品里也能看出姓名归属
        fx = spec.face[0] + spec.face[2] / 2
        fy = spec.face[1] + spec.face[3]
        tx, ty = x + tag_w / 2, y
        if ((tx - fx) ** 2 + (ty - fy) ** 2) ** 0.5 > 12:
            draw.line((fx, fy, tx, ty), fill=(10, 20, 40),
                      width=leader_w + 2)
            draw.line((fx, fy, tx, ty), fill=COLOR_WHITE, width=leader_w)
        draw.rounded_rectangle((x, y, x + tag_w, y + tag_h),
                               radius=tag_h * 0.28, fill=COLOR_LABELED)
        draw.text((x + tag_w / 2, y + tag_h / 2), spec.name,
                  font=load_font(spec.size), fill=COLOR_WHITE, anchor="mm")

    destination = Path(output_path) if output_path else default_output_path(project, photo)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "JPEG", quality=95, subsampling=0)
    return destination

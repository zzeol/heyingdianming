"""姓名标签避让布局：界面画布与导出标注图共用同一套约定。

对应决策（分支 4①② / 方案 6.2）：
- 标签贴在框正下方；与已放标签或人脸框冲突时依次错位避让
- 下方放不下改框上方，再做左右小幅偏移；最后兜底仍保证姓名可见
- 只负责"位置"，字号由调用方按各自渲染引擎（Qt / Pillow）测量后给定

密集合影修正（prefer_near）：
  旧规则把"不遮人脸"当硬约束，几十人的合影里框下方几乎总压着下一排人脸，
  标签于是一行行往外挪，最终落到几百像素外的空隙，姓名与本人完全脱节。
  就近模式下"不遮人脸"降为打分项：宁可轻微压住旁边人脸，也不让标签远离
  自己的框；调用方再画一条引导线连回框底，保证归属始终可读。
"""
from __future__ import annotations

Rect = tuple[float, float, float, float]  # x, y, w, h


def intersects(a: Rect, b: Rect, margin: float = 0.0) -> bool:
    """两个矩形是否相交；margin > 0 表示额外留一点空隙。"""
    return (a[0] < b[0] + b[2] + margin and b[0] < a[0] + a[2] + margin
            and a[1] < b[1] + b[3] + margin and b[1] < a[1] + a[3] + margin)


def conflict_count(placed: list[Rect], faces: list[Rect]) -> int:
    """布局质量自检：标签互相重叠 + 标签压人脸框的总冲突对数。"""
    count = 0
    for index, first in enumerate(placed):
        for second in placed[index + 1:]:
            if intersects(first, second):
                count += 1
        for face in faces:
            if intersects(first, face):
                count += 1
    return count


def tag_overlap_count(placed: list[Rect]) -> int:
    """只数标签之间的重叠：就近模式下这是唯一不允许的硬冲突。"""
    return sum(1 for index, first in enumerate(placed)
               for second in placed[index + 1:] if intersects(first, second))


def _clamp_x(x: float, width: float, bounds: Rect) -> float:
    left = bounds[0]
    right = bounds[0] + bounds[2] - width
    if right < left:
        return left
    return max(left, min(x, right))


def _inside(rect: Rect, bounds: Rect) -> bool:
    return (rect[0] >= bounds[0] - 0.01
            and rect[1] >= bounds[1] - 0.01
            and rect[0] + rect[2] <= bounds[0] + bounds[2] + 0.01
            and rect[1] + rect[3] <= bounds[1] + bounds[3] + 0.01)


def _candidates(tag: Rect, face: Rect, placed: list[Rect], faces: list[Rect],
                bounds: Rect, max_down: int, max_up: int,
                shifts: tuple[float, ...]) -> list[tuple[float, int, Rect]]:
    """按「离自己框的距离」由近到远列出合法候选 (distance, 压脸数, rect)。

    标签之间的重叠是硬约束，直接过滤；压人脸只计数，由调用方决定取舍。
    """
    _, _, width, height = tag
    step = height + 2
    base_x, base_y = tag[0], face[1] + face[3] + 2
    rows: list[tuple[float, float]] = []          # (行 y, 该行距离基准)
    for offset in range(max_down):
        rows.append((base_y + offset * step, offset * step))
    for offset in range(max_up):
        rows.append((face[1] - height - 2 - offset * step, (offset + 1) * step))
    result: list[tuple[float, int, Rect]] = []
    for y, row_distance in rows:
        for shift in shifts:
            x = _clamp_x(base_x + shift * width, width, bounds)
            rect = (x, y, width, height)
            if not _inside(rect, bounds):
                continue
            if any(intersects(rect, other) for other in placed):
                continue
            face_hits = sum(1 for other in faces if intersects(rect, other))
            distance = row_distance + abs(x - base_x) * 0.6
            result.append((distance, face_hits, rect))
    return result


def plan_tag_layout(items: list[tuple[Rect, Rect]], faces: list[Rect],
                    bounds: Rect, max_down: int = 10, max_up: int = 5,
                    shifts: tuple[float, ...] = (0.0, -0.35, 0.35,
                                                 -0.8, 0.8),
                    prefer_near: bool = False) -> list[Rect]:
    """按框从上到下的顺序，给每个标签找一个不打架的位置。

    items: [(标签初始矩形, 对应人脸框矩形)]，标签初始矩形一般是框下方居中。
    faces: 全部人脸框矩形（含未标注框），用于"不遮人脸"判定。
    bounds: 图像边界，标签不得越界。
    prefer_near: 密集合影模式。压 1 个人脸框折算约一行的距离，于是
        「框下方轻微压到旁人脸」胜过「跑到远处空隙」，姓名不会与本人脱节。
        默认 False 保持"绝不遮脸"的原始约定（导出图旧行为与既有测试）。
    返回与 items 同序、同尺寸的标签矩形列表。

    避让顺序：下移错位 → 左右小幅偏移 → 上移错位；仍无合法候选则回到
    框下方居中兜底，保证姓名一定可见（宁可重叠也不丢名字）。
    """
    placed: list[Rect] = []
    result: list[Rect] = []
    for tag, face in items:
        _, _, width, height = tag
        step = height + 2
        candidates = _candidates(tag, face, placed, faces, bounds,
                                 max_down, max_up, shifts)
        rect: Rect | None = None
        if prefer_near:
            # 打分：离框距离 + 每个被压人脸框约一行的代价
            best = min(candidates,
                       key=lambda c: (c[0] + c[1] * step, c[0]),
                       default=None)
            if best is not None:
                rect = best[2]
        else:
            rect = next((c[2] for c in candidates if c[1] == 0), None)
        if rect is None:
            rect = (_clamp_x(tag[0], width, bounds),
                    face[1] + face[3] + 2, width, height)
        result.append(rect)
        placed.append(rect)
    return result

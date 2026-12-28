"""从矢量母版 assets/app_icon.svg 生成 Windows 多尺寸 .ico 与预览图。

用法：.venv/Scripts/python.exe tools/make_icon.py
纯本地离线渲染（QtSvg → QImage → Pillow），不联网。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "assets" / "app_icon.svg"
ICO = ROOT / "assets" / "app_icon.ico"
PREVIEW = ROOT / "界面预览_合影点名_图标.png"
DESKTOP = ROOT / "界面预览_合影点名_桌面图标效果.png"
SIZES = (16, 24, 32, 48, 64, 128, 256)
MASTER = 1024


def render_svg(size: int) -> Image.Image:
    renderer = QSvgRenderer(str(SVG))
    if not renderer.isValid():
        raise RuntimeError(f"SVG 无法解析：{SVG}")
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return Image.frombytes("RGBA", (size, size), bytes(rgba.bits()))


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication([])
    master = render_svg(MASTER)
    variants = {s: master.resize((s, s), Image.Resampling.LANCZOS) for s in SIZES}
    variants[256].save(ICO, format="ICO", sizes=[(s, s) for s in SIZES])
    print(f"ICO：{ICO}  {ICO.stat().st_size} bytes  尺寸={SIZES}")

    # 预览图：大图 + 各尺寸 + 深色背景对照
    canvas = Image.new("RGB", (940, 460), "#F4F7FC")
    draw = ImageDraw.Draw(canvas)
    font_path = "C:/Windows/Fonts/msyh.ttc"
    title = ImageFont.truetype(font_path, 26)
    label = ImageFont.truetype(font_path, 15)
    small = ImageFont.truetype(font_path, 13)
    draw.text((36, 24), "合影点名 · 应用图标", fill="#1B2A4A", font=title)
    draw.text((36, 62), "合影人物 + 人脸检测取景框 + 姓名标签牌", fill="#5C6F91", font=label)

    # 左侧大图（256）
    draw.rounded_rectangle((36, 104, 316, 384), radius=18, fill="#FFFFFF",
                           outline="#DCE5F5", width=2)
    canvas.paste(variants[256], (48, 116), variants[256])
    draw.text((116, 392), "256 × 256", fill="#5C6F91", font=small)

    # 右侧各尺寸在浅色底
    draw.rounded_rectangle((344, 96, 904, 258), radius=18, fill="#FFFFFF",
                           outline="#DCE5F5", width=2)
    x = 372
    for s in (128, 64, 48, 32, 24, 16):
        y = 232 - s          # 底边统一对齐到 232，标签放下方不遮挡
        canvas.paste(variants[s], (x, y), variants[s])
        draw.text((x, 236), f"{s}px", fill="#5C6F91", font=small)
        x += s + 34

    # 右侧各尺寸在深色底（验证浅色元素对比）
    draw.rounded_rectangle((344, 268, 904, 384), radius=18, fill="#142038")
    x = 372
    for s in (64, 48, 32, 24, 16):
        y = 352 - s
        canvas.paste(variants[s], (x, y), variants[s])
        draw.text((x, 358), f"{s}px", fill="#A9BDD9", font=small)
        x += s + 52

    canvas.save(PREVIEW)
    print(f"预览图：{PREVIEW}  {canvas.size}")

    # 桌面快捷方式效果模拟（深色壁纸 + 48px 图标 + 快捷方式角标 + 名称）
    desk = Image.new("RGB", (420, 240))
    dp = desk.load()
    for y in range(240):
        t = y / 239
        for x in range(420):
            dp[x, y] = (int(16 + 14 * t), int(20 + 10 * t), int(34 + 18 * t))
    dd = ImageDraw.Draw(desk)
    ix, iy = 186, 68
    desk.paste(variants[48], (ix, iy), variants[48])
    dd.rounded_rectangle((ix + 30, iy + 30, ix + 46, iy + 46), radius=2,
                         fill="#FFFFFF", outline="#C5D2E8", width=1)
    dd.line([(ix + 33, iy + 43), (ix + 41, iy + 35)], fill="#1266F0", width=2)
    dd.polygon([(ix + 43, iy + 33), (ix + 43, iy + 39), (ix + 37, iy + 33)],
               fill="#1266F0")
    name = "合影点名"
    bbox = dd.textbbox((0, 0), name, font=label)
    tx = (420 - (bbox[2] - bbox[0])) // 2
    dd.text((tx, 132), name, fill="#FFFFFF", font=label,
            stroke_width=1, stroke_fill="#000000")
    desk.save(DESKTOP)
    print(f"桌面效果：{DESKTOP}  {desk.size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

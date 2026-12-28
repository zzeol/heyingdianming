# 第三方组件许可清单

本软件为**本地离线、免费使用**的桌面工具，全部依赖均为允许免费再分发的开源组件；
无 License 密钥、无联网激活、无授权校验代码。本文件随安装包一同分发。

许可标注取自本机虚拟环境中各发行包的 `METADATA`（`License-Expression` / `License`
字段），最终以各项目官方 LICENSE 文本为准。

## 随安装包一同分发的运行时组件

| 组件 | 版本 | 许可 | 来源 |
|------|------|------|------|
| Python（运行时，由 PyInstaller 打包） | 3.13.x | PSF License (Python Software Foundation License) | https://www.python.org/ |
| PySide6 / Qt for Python（含 Qt 6 运行时库与插件） | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`（Qt 官方另有 Qt exception） | https://pyside.org/ · https://www.qt.io/ |
| opencv-python（OpenCV 本体 + Python 绑定） | 5.1.0.95 | Apache 2.0 | https://github.com/opencv/opencv-python · https://opencv.org/ |
| Pillow | 13.0.0 | MIT-CMU (HPND) | https://python-pillow.github.io/ |
| numpy | 2.5.5 | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | https://numpy.org/ |
| openpyxl | 3.1.5 | MIT | https://openpyxl.readthedocs.io/ |
| face_detection_yunet_2023mar.onnx（YuNet 人脸检测模型） | 2023mar | Apache-2.0 | https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet |

许可义务要点：
- **LGPL-3.0**：Qt 库以动态链接方式使用，未修改 Qt 源码；须保留本清单与上游版权/许可声明，
  并允许使用者替换 Qt 库。安装包内 Qt 库以独立 DLL 形式提供，满足替换要求。
- **Apache-2.0 / MIT / BSD / HPND / PSF**：保留版权声明与许可文本即可再分发。
- 模型文件只用于**人脸检测定位**；本软件不加载任何特征提取 / 身份比对模型，不生成、
  不存储人脸特征向量。

## 仅用于构建、不随安装包分发的工具

| 组件 | 版本 | 许可 | 来源 |
|------|------|------|------|
| PyInstaller | 6.22.3 | `GPLv2-or-later with a special exception`（明确允许用于构建并分发闭源/自有许可的应用；bootloader 部分带例外） | https://pyinstaller.org/ |
| pyinstaller-hooks-contrib | 2026.11 | GPLv2 with PyInstaller exception / 部分 hook 为 MIT | https://github.com/pyinstaller/pyinstaller-hooks-contrib |
| altgraph | 0.17.5 | MIT | https://altgraph.readthedocs.io/ |
| NSIS（Nullsoft Scriptable Install System） | 3.13 | zlib license（含 libpng 等第三方条款，见 NSIS 自带 COPYING） | https://nsis.sourceforge.io/ · 便携版取自 Chocolatey `nsis.portable` |

## 明确不随包分发的内容

- **中文字体**：导出图标注与界面姓名标签均使用 Windows 系统自带的
  Microsoft YaHei（`msyh.ttc` / `msyhbd.ttc`）或 SimHei（`simhei.ttf`），
  安装包**不包含任何字体文件**，规避字体再分发许可问题。
- **照片、名单、活动项目数据**：全部留在用户本机，安装包不含任何用户数据。
- **网络组件**：不含更新检查、遥测、崩溃上报、账号或激活相关代码与库。

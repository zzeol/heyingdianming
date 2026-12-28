# 合影点名（heyingdianming）

> 离线集体合影人脸检测与姓名标注工具 · Windows 桌面 · v1.0.0
>
> 作者：荆水龙泉

## 它解决什么问题

毕业照、年会合影、活动合照拍完之后，最费劲的往往不是拍照，而是「这张照片里谁是谁」：几十上百张脸，对照名单一个个认、一个个写，容易漏、容易重、改一次名字要重做一遍。

`合影点名` 的思路是**机器找脸，人来点名**：

- 用 OpenCV YuNet 在本地自动检测人脸位置，画出每个人脸框；
- 由你对照真实名单，逐一把姓名点到对应的人脸上；
- 导出带姓名标签的标注图和核对表，直接用于分发、核对、洗印。

它**不做身份识别 / 1:N 人脸比对**，也**不会上传任何照片**：不联网、不遥测、不存人脸特征向量。所有照片、名单和标注都只留在你自己的电脑里。

## 功能一览

| 功能 | 说明 |
|---|---|
| 一步「选择文件夹」 | 选好存放合影的文件夹即可开始，无需先建项目；标注数据自动保存在该文件夹的 `project.json` |
| 自动检测人脸 | 导入照片后自动定位人脸框，CPU 可跑，纯本地推理 |
| 名单与标记双向联动 | 点右侧姓名自动选中对应人脸；点画面上的人脸同步高亮名单；拖拽姓名到人脸上可改绑 |
| 名单可改名、可删除 | 打错字直接右键 / F2 改名，Delete 删除；支持撤销与重做 |
| 每张照片独立名单 | 同一次活动里不同合影各用各的名单，互不串号 |
| 隐藏 / 显示姓名 | 一键切换，方便对照原图检查 |
| 放大、平移浏览 | 滚轮缩放，放大后按住鼠标拖动查看细节 |
| 就近标签布局 | 姓名标签自动避让、带引导线，尽量贴近对应人脸 |
| 一键导出 | 导出带姓名标签的标注图片，以及 CSV / Excel 核对表，并可一键打开导出目录 |
| 内置示例 | 首次启动自带 37 人小学毕业照示例与完整标注，打开即可试手；若选定文件夹里已有该示例照，也会按内容识别并自动套用标注，不覆盖已有成果 |

## 下载安装

前往 [Releases](https://github.com/zzeol/heyingdianming/releases) 下载 `v1.0.0`：

- **安装包**：`heyingdianming_setup_v1.0.0.exe`（Windows 图形安装向导，含桌面与开始菜单快捷方式）
- **便携版**：`heyingdianming_portable_v1.0.0.zip`（解压即用，无需安装）

仅支持 Windows 10 / 11 64 位，完全离线运行，无需注册、无需联网激活。

## 上手五步

1. 打开软件，默认会显示内置的 37 人毕业照示例，可先随便点、改、撤销，熟悉操作。
2. 点左上角 **「选择文件夹」**，选中存放你合影照片的文件夹（照片放不放进 `photos` 子目录都可以）。
3. 软件自动检测每张照片的人脸，并在右侧生成该照片的独立名单。
4. 对照真实名单：在右侧姓名上拖拽到对应人脸完成绑定；点姓名可定位到人脸，点人脸可高亮名单；打错的名字右键改名或删除。
5. 点 **「导出」**，生成标注图与核对表，再点 **「打开导出目录」** 取用。

> 你随时可以点 **「隐藏姓名」** 看原图，或按 Ctrl+Z / Ctrl+Y 撤销、重做。标注结果保存在所选文件夹的 `project.json`，换台电脑连同文件夹一起拷走即可继续。

## 从源码运行

需要 Python 3.11+（推荐 3.13）：

```bash
git clone https://github.com/zzeol/heyingdianming.git
cd heyingdianming
pip install -r requirements.txt
python run.py
```

运行测试与自检：

```bash
pytest -q
python tools/selfcheck.py
```

## 自己打包

```bash
python build.py                 # PyInstaller 生成 dist/GroupPhotoAnnotator
python tools/make_installer.py  # 需要 NSIS 3.13，生成 dist/合影点名_安装包_v1.0.0.exe
python tools/make_portable.py   # 生成 dist/合影点名_便携版_v1.0.0.zip
```

图标母版在 `assets/app_icon.svg`，可用 `python tools/make_icon.py` 重新生成多尺寸 ICO；
内置示例由 `tools/make_example.py` 基于 YuNet 检测结果生成 `assets/example/project.json`。

## 隐私与许可

- **隐私**：软件不含任何联网请求、账号、更新检查或崩溃上报；照片与人脸框只在本机内存中处理，不生成、不保存人脸特征向量。详见 `app/core/detect.py` 与 `app/core/project.py`。
- **自有代码**：[MIT License](LICENSE)，Copyright (c) 2026 荆水龙泉。
- **第三方组件**：PySide6 / Qt、OpenCV、YuNet 模型、Pillow、numpy、openpyxl、Python、PyInstaller、NSIS 等，完整清单与许可义务见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。
- **内置示例照片**：`assets/example/示例_小学毕业照.png` 仅用于功能演示，演示姓名为「学生01…」「老师01…」占位，请勿挪作他用。

欢迎 Star、提 Issue 或 Pull Request。

# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 单目录打包配置（M4）。

设计取舍（均来自已落定决策）：
- 单目录 onedir + NSIS 做单个安装包，不用 --onefile（启动解压慢）
- console=False：非技术用户双击即用，不弹黑框
- YuNet 模型随包内置到 _internal/assets，运行时由 detect.bundle_roots() 定位
- 排除 WebEngine / Pdf / 3D / QML 等用不到的 Qt 大模块，控制安装包体积
- 不打包任何字体：中文标签用 Windows 系统自带中文字体，规避字体再分发许可
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

# 由 build.py 从 app/version.py 生成；给 exe 写入 Windows 文件版本资源
VERSION_INFO = str(Path('tools/build/file_version_info.txt').resolve())
# 应用图标：矢量母版 assets/app_icon.svg → tools/make_icon.py 生成多尺寸 ICO
ICON = str(Path('assets/app_icon.ico').resolve())

MODEL = 'assets/face_detection_yunet_2023mar.onnx'

datas = [
    (MODEL, 'assets'),
    # 窗口标题栏图标：exe icon= 只管文件图标，Qt 窗口图标需运行时读该文件
    ('assets/app_icon.ico', 'assets'),
    # 内置示例（小学毕业照 + 37 人预标注名单），首次启动与空文件夹自动写入
    ('assets/example', 'assets/example'),
    ('THIRD_PARTY_LICENSES.md', '.'),
]
# 第三方许可文本尽量随包携带，找不到也不阻断构建
for _license_dir in ('licenses',):
    datas += collect_data_files('PySide6', includes=[f'{_license_dir}/*'])

hiddenimports = [
    'cv2', 'numpy', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFont',
    'openpyxl', 'openpyxl.reader.excel',
]

excludes = [
    # 用不到的 Qt 大模块（PySide6_Addons / Essentials 里体积最大的部分）
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
    'PySide6.QtWebEngineQuick', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets',
    'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.Qt3DInput',
    'PySide6.Qt3DLogic', 'PySide6.Qt3DAnimation', 'PySide6.Qt3DExtras',
    'PySide6.QtCharts', 'PySide6.QtDataVisualization',
    'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtQml',
    'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets',
    'PySide6.QtBluetooth', 'PySide6.QtNfc', 'PySide6.QtPositioning',
    'PySide6.QtSerialPort', 'PySide6.QtSensors', 'PySide6.QtTest',
    'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtOpenGLWidgets',
    'PySide6.QtNetworkAuth', 'PySide6.QtRemoteObjects',
    'PySide6.QtSvgWidgets', 'PySide6.QtUiTools',
    # 与本项目无关的重依赖 / 开发期依赖
    'matplotlib', 'pandas', 'scipy', 'sklearn', 'torch', 'tensorflow',
    'tkinter', 'pytest', 'IPython', 'jupyter', 'notebook',
    'PyInstaller', 'altgraph',
]

a = Analysis(
    ['run.py'],
    pathex=['.'],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# 显式剔除 Qt 插件/二进制中体积大且用不到的部分，避免 hook 连带收集
_DROP_KEYS = (
    'Qt6WebEngine', 'QtWebEngine', 'Qt6Pdf', 'Qt6Quick', 'Qt6Qml',
    'Qt63D', 'Qt6Designer', 'Qt6Charts', 'Qt6DataVisualization',
    'Qt6Multimedia', 'Qt6Sensors', 'Qt6Positioning',
    # 只做静态图片检测与渲染，用不到视频 IO 编解码器与 AVIF 插件
    'opencv_videoio_ffmpeg', '_avif.cp',
)
a.binaries = [b for b in a.binaries
              if not any(k in b[0] for k in _DROP_KEYS)]
a.datas = [d for d in a.datas
           if not any(k in d[0] for k in _DROP_KEYS)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GroupPhotoAnnotator',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=VERSION_INFO,
    icon=ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='GroupPhotoAnnotator',
)

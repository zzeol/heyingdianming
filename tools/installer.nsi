; M4 单安装包脚本 —— 合影点名
; 由 tools/make_installer.py 调用（会传 /DAPPFILES /DOUTFILE /DLICENSEFILE /DAPPVERSION /DAUTHOR /DAPPICON）
; 设计约束：装到当前用户目录、无需管理员权限、无联网、无账号、无激活
Unicode true
!include "MUI2.nsh"

Name "合影点名"
!define MUI_ABORTWARNING
!define APPNAME "合影点名"
; 版本号唯一来源是 app/version.py，由 make_installer.py 用 /DAPPVERSION 传入
!ifndef APPVERSION
  !error "缺少 APPVERSION：请通过 tools/make_installer.py 编译"
!endif
!ifndef AUTHOR
  !error "缺少 AUTHOR：请通过 tools/make_installer.py 编译"
!endif
!ifndef APPICON
  !error "缺少 APPICON：请通过 tools/make_installer.py 编译"
!endif
; MUI2 默认会用自带安装图标覆盖 Icon 指令，必须先定义 MUI_ICON / MUI_UNICON
!define MUI_ICON "${APPICON}"
!define MUI_UNICON "${APPICON}"
Icon "${APPICON}"
UninstallIcon "${APPICON}"
Caption "${APPNAME} ${APPVERSION} 安装"
VIProductVersion "${APPVERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "ProductVersion" "${APPVERSION}"
VIAddVersionKey "FileVersion" "${APPVERSION}"
VIAddVersionKey "CompanyName" "${AUTHOR}"
VIAddVersionKey "FileDescription" "${APPNAME} 安装包"
VIAddVersionKey "LegalCopyright" "Copyright (C) 2026 ${AUTHOR}"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\GroupPhotoAnnotator"

!ifdef OUTFILE
  OutFile "${OUTFILE}"
!else
  !error "缺少 OUTFILE：请通过 tools/make_installer.py 编译"
!endif

InstallDir "$LOCALAPPDATA\合影点名"
RequestExecutionLevel user          ; 不需要管理员权限
SetCompressor /SOLID lzma
ShowInstDetails show
ShowUninstDetails show

!insertmacro MUI_PAGE_WELCOME
!ifdef LICENSEFILE
  !insertmacro MUI_PAGE_LICENSE "${LICENSEFILE}"
!endif
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\GroupPhotoAnnotator.exe"
!define MUI_FINISHPAGE_RUN_TEXT "立即运行合影点名"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Section "主程序" SEC01
  SectionIn RO
  SetOutPath "$INSTDIR"
  ; 单目录 PyInstaller 产物整体装入（含 _internal/assets 内的 YuNet 模型）
  File /r "${APPFILES}\*.*"
  ; 覆盖安装时清理旧版示例文件名残留
  Delete "$INSTDIR\_internal\assets\example\小学毕业照.png"

  WriteUninstaller "$INSTDIR\卸载合影点名.exe"

  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  ; 必须显式传图标文件：省略时 NSIS 会把 $INSTDIR 目录写成图标源，桌面显示默认文件夹图标
  CreateShortCut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\GroupPhotoAnnotator.exe" "" "$INSTDIR\GroupPhotoAnnotator.exe" 0
  CreateShortCut "$SMPROGRAMS\${APPNAME}\卸载.lnk" "$INSTDIR\卸载合影点名.exe"
  CreateShortCut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\GroupPhotoAnnotator.exe" "" "$INSTDIR\GroupPhotoAnnotator.exe" 0

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${APPVERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "${AUTHOR}"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" "$INSTDIR\卸载合影点名.exe"
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  ; 刚关闭主程序时 Windows 可能尚未释放 DLL 句柄，给一点时间避免跳过文件
  Sleep 800
  Delete "$INSTDIR\卸载合影点名.exe"
  ; 删除安装目录（用户活动项目不放在安装目录内）；/REBOOTOK 兜底被占用文件
  RMDir /r /REBOOTOK "$INSTDIR"
  Delete "$DESKTOP\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\卸载.lnk"
  RMDir "$SMPROGRAMS\${APPNAME}"
  DeleteRegKey HKCU "${UNINSTKEY}"
SectionEnd

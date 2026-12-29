# ImageEditor 2.0

给照片补上"拍摄地点"，顺便裁剪、改拍摄日期。一套代码同时出**安卓 APK**和**Windows 版**。

- 版本：2.0.0（build 2）
- 包名：`com.flet.photo_location`（与 v1 相同，覆盖升级不共存）
- 技术栈：Python 3.12 + Flet 1.2 + Pillow + piexif

## 三个功能

| 页面 | 能做什么 |
| --- | --- |
| 位置信息 | 读出现有 EXIF（格式、相机、时间、坐标）；输入经纬度（十进制度或度分秒，自动换算）写入照片；高德/腾讯、百度坐标自动纠偏成 WGS-84；可按地名查坐标 |
| 裁剪 | 1:1 / 9:16 / 3:4 / 自由，可拖框，另存副本不动原图 |
| 日期 | 改拍摄/数字化/文件修改时间，带 ±1 天 ±1 小时快捷微调 |

界面左侧是一条**常驻图标栏**：只有符号不写文字，鼠标悬停显示名字，长按可上下拖拽换顺序并记住。
左上角是**浅色 / 深色切换**（浅色时显示月亮、深色时显示太阳），选择会被记住。

> 本次只构建 Windows 版；安卓的签名与打包脚本（`build_apk.ps1`）已备好，需要时运行即可。

## 直接跑起来

```powershell
# 第一次：建虚拟环境
python -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
.venv\Scripts\pip.exe install flet-cli "flet[all]" piexif pillow

# 开发模式（浏览器里看，改代码自动刷新）
.venv\Scripts\flet.exe run -w -p 8551 main.py

# 带一张图启动，方便调试
.venv\Scripts\flet.exe run -w -p 8551 main.py -- D:\照片\test.jpg
```

## 跑测试

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 打包

```powershell
# 安卓（签名参数见 docs/升级与签名说明.md）
$env:JAVA_HOME='C:\Program Files\Android\Android Studio\jbr'
$env:ANDROID_HOME="$env:LOCALAPPDATA\Android\Sdk"
.venv\Scripts\flet.exe build apk --bundle-id com.flet.photo_location `
  --build-version 2.0.0 --build-number 2 `
  --android-signing-key-store keys\imageeditor-release.jks `
  --android-signing-key-store-password ImageEditor2026 `
  --android-signing-key-alias imageeditor `
  --android-signing-key-password ImageEditor2026

# Windows
.venv\Scripts\flet.exe pack main.py --name ImageEditor --icon assets\icon.ico
```

产物：`build\apk\ImageEditor.apk`、`dist\ImageEditor.exe`。

## 目录

```
main.py               入口（配页面、挂服务、放外壳）
app/theme.py          颜色 / 字号 / 按钮
app/shell.py          顶栏 + 功能目录 + 内容区 + 保存栏
app/features/         三个功能页（加功能就在这里加文件）
app/core/             坐标 / EXIF / 格式转换 / 裁剪 / 批量流水线（纯逻辑，有测试）
assets/               图标
keys/                 安卓签名（务必备份）
tests/                20 个单元测试
docs/                 四份说明文档
```

## 文档

- `docs/使用说明.md` —— 怎么用，遇到问题怎么办
- `docs/开发与扩展指南.md` —— 加一个新功能页的三步
- `docs/升级与签名说明.md` —— 为什么 v1→v2 要卸载一次、keystore 怎么保管
- `docs/全流程规划.md` —— 这次升级怎么规划的、验证清单、已知限制

## 已知限制

- 不支持 HEIC（需先导出 JPEG）
- 安卓部分机型改不了相册原文件，会自动改为"保存到相册"
- v1 签名私钥已丢失，v1→v2 必须卸载一次安装；v2 起可长期覆盖升级
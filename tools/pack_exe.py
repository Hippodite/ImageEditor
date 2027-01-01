"""把 ImageEditor 打成 Windows x64 单文件 exe。

用法（在工程根目录）：
    .venv\\Scripts\\python.exe tools\\pack_exe.py

产物：dist\\ImageEditor_v2.2.exe
AI 三个库（onnxruntime / opencv / rembg）不是纯 Python，PyInstaller 自动分析收不全，
这里用 --collect-all 强制带上它们的二进制与数据文件；numba/llvmlite/pymatting
是 rembg 顶层导入链上的依赖（alpha matting 用），也一并收集，避免运行时报缺模块。
视频去字幕用的 ffmpeg 来自 imageio-ffmpeg 自带的二进制（binaries/ffmpeg-win-x86_64-*.exe），
同样用 --collect-all imageio_ffmpeg 打进 exe，运行时自动解压可用，用户不用另装 ffmpeg。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "ImageEditor_v2.2"
VERSION = "2.2.0"

EXTRA = [
    "--clean",
    "--noconfirm",
    "--collect-all", "onnxruntime",
    "--collect-all", "cv2",
    "--collect-all", "rembg",
    "--collect-all", "pymatting",
    "--collect-all", "numba",
    "--collect-all", "llvmlite",
    "--collect-all", "scipy",
    "--collect-all", "imageio_ffmpeg",
    # 打包机自身的工具 / 测试框架不需要进 exe
    "--exclude-module", "PyInstaller",
    "--exclude-module", "pytest",
    "--exclude-module", "tkinter",
    "--exclude-module", "matplotlib",
]


def main() -> int:
    sys.argv = [
        "flet", "pack", "main.py",
        "--name", NAME,
        "--icon", "assets/icon.ico",
        "--product-name", "ImageEditor",
        "--product-version", VERSION,
        "--file-version", f"{VERSION}.0",
        "--file-description", "ImageEditor 图片工具",
        "-y",
        "--",
        *EXTRA,
    ]
    from flet_cli.cli import main as flet_main

    try:
        flet_main()
    except SystemExit as exc:
        return int(exc.code or 0)
    exe = ROOT / "dist" / f"{NAME}.exe"
    if exe.exists():
        print(f"[pack_exe] OK {exe} {exe.stat().st_size / 1024 / 1024:.1f} MB")
        return 0
    print("[pack_exe] 没有找到产物", exe)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

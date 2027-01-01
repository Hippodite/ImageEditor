"""ImageEditor 入口。

一个文件只做三件事：配好页面、把服务挂上去、把外壳放进来。
真正的功能都在 app/ 目录里，想看某个功能就从 app/features/ 里找。
"""

from __future__ import annotations

import sys
from pathlib import Path

import flet as ft

from app import theme
from app.context import FILE_PANEL_WIDTH, AppCtx
from app.prefs import Prefs
from app.session import Session
from app.shell import Shell

APP_TITLE = "ImageEditor"


def fit_desktop_window(page: ft.Page) -> None:
    """桌面上把窗口开成手机比例 + 左侧常驻文件面板，并且不超过屏幕可用高度。

    手机版没有左侧文件面板（窄屏）；电脑版窗口宽度 = 原内容宽度 460 + 文件面板 208，
    这样左侧常驻文件面板和原来的功能页面并排显示，互不遮挡。
    Windows 上 ``page.window.width`` 用的是逻辑像素，屏幕高瘦的小笔记本
    （物理 1024 高、200% 缩放）只有 500 多逻辑像素高，写死 900 会被裁掉，
    所以这里按系统 DPI 算一个能放下的尺寸。
    """
    width, height = 460 + FILE_PANEL_WIDTH, 900
    if sys.platform == "win32":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            physical_h = user32.GetSystemMetrics(1)
            physical_w = user32.GetSystemMetrics(0)
            dpi = 96
            try:
                dpi = user32.GetDpiForSystem() or 96
            except Exception:
                pass
            scale = dpi / 96 if dpi else 1
            height = int(min(height, physical_h / scale - 64))
            width = int(min(width, physical_w / scale - 48))
        except Exception:
            pass
    try:
        page.window.width = max(360, width)
        page.window.height = max(420, height)
        page.window.min_width = min(600, max(360, width))
        page.window.min_height = 420
    except Exception:
        pass


async def main(page: ft.Page) -> None:
    page.title = APP_TITLE
    # 原生控件统一用浅色主题，颜色全部由 app/theme.py 自己控制
    try:
        page.theme_mode = ft.ThemeMode.LIGHT
    except Exception:
        pass
    page.bgcolor = theme.PAPER

    for attribute, value in (("padding", 0), ("spacing", 0)):
        try:
            setattr(page, attribute, value)
        except Exception:
            pass

    # 桌面窗口给一个手机比例，打开就是这样
    fit_desktop_window(page)

    storage = ft.SharedPreferences()
    picker = ft.FilePicker()
    share = ft.Share()
    for service in (storage, picker, share):
        try:
            page.services.append(service)
        except Exception:
            pass

    prefs = Prefs(storage)
    await prefs.load()
    theme.apply(prefs.dark_mode)
    page.bgcolor = theme.PAPER

    session = Session()
    # 开发/自测用：启动时带图片路径可直接预选，例如 flet run main.py -- 图1.jpg
    initial = [Path(arg) for arg in sys.argv[1:] if Path(arg).exists()]
    if initial:
        session.set_files(initial)

    ctx = AppCtx(page, prefs, session, picker, share)

    # 整窗只放一个容器：切换深浅色时换掉它里面的内容，不动 page 的控件列表，
    # 也不在运行中改 page.theme_mode（桌面端那样做会让窗口直接退出）。
    root = ft.Container(expand=True, bgcolor=theme.PAPER)
    page.add(root)

    def paint(container: ft.Control) -> None:
        root.content = container
        root.bgcolor = theme.PAPER
        try:
            root.update()
        except Exception:
            pass

    def apply_theme(dark: bool) -> None:
        """切换深浅色：换色板 -> 重新建一套界面（颜色天然正确，选中的图片不丢）。"""
        theme.apply(dark)
        page.bgcolor = theme.PAPER
        new_shell = Shell(ctx)
        page.on_resize = new_shell.on_resize
        paint(new_shell.control)

    ctx.on_theme_change = apply_theme

    shell = Shell(ctx)
    page.on_resize = shell.on_resize
    paint(shell.control)


if __name__ == "__main__":
    ft.run(main)

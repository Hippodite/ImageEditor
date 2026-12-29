"""把页面共享的东西收在一个对象里，往下传给各个功能页。

页面自己不去找 page / prefs / file_picker，都从这里拿，
以后加功能页时只需要拿到 ``ctx`` 就行。
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Optional

import flet as ft

from . import theme
from .prefs import Prefs
from .session import Session

RAIL_WIDTH = 64


class AppCtx:
    def __init__(self, page: ft.Page, prefs: Prefs, session: Session,
                 picker: ft.FilePicker, share: ft.Share):
        self.page = page
        self.prefs = prefs
        self.session = session
        self.picker = picker
        self.share = share
        self.is_android = getattr(page, "platform", None) == ft.PagePlatform.ANDROID
        # 切换深浅色后要整窗重建，入口在 main.py 里注册
        self.on_theme_change = None

    # ---------- 布局 ----------
    @property
    def rail_width(self) -> int:
        return RAIL_WIDTH

    @property
    def content_width(self) -> int:
        """内容可用宽度。

        桌面窗口的 ``page.width`` 是物理像素（高 DPI 会比窗口设置值大一截），
        所以优先用 ``page.window.width``（逻辑像素），拿不到才退回页面宽度。
        """
        width = 0
        try:
            width = int(self.page.window.width or 0)
        except Exception:
            width = 0
        if width < 240:
            width = int(self.page.width or 420)
        return max(240, width - self.rail_width - theme.PAD_PAGE * 2)

    # ---------- 选图 ----------
    async def pick(self, multiple: bool = True) -> list[Path]:
        try:
            files = await self.picker.pick_files(
                dialog_title="选择图片",
                allow_multiple=multiple,
                file_type=ft.FilePickerFileType.IMAGE,
            )
        except Exception as exc:
            self.toast(f"选图失败：{exc}", error=True)
            return []
        paths = []
        for item in files or []:
            path = getattr(item, "path", None)
            if path:
                paths.append(Path(path))
        return paths

    # ---------- 提示 ----------
    def toast(self, message: str, error: bool = False) -> None:
        try:
            self.page.show_dialog(
                ft.SnackBar(
                    content=ft.Text(message, color=theme.WHITE if not theme.DARK_MODE else theme.PAPER,
                                    size=13),
                    bgcolor=theme.WARN if error else theme.TOAST,
                    duration=3200,
                    behavior=ft.SnackBarBehavior.FLOATING,
                    margin=12,
                )
            )
        except Exception:
            pass

    # ---------- 输出目录 ----------
    def export_dir(self, source: Path) -> Path:
        """安卓上没权限改原图时的落盘位置；桌面直接放在原图旁边。"""
        if self.is_android:
            folder = Path(tempfile.gettempdir()) / "ImageEditor_exports"
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        return Path(source).parent

    # ---------- 保存到相册 ----------
    async def save_pending(self) -> None:
        paths = list(self.session.pending_exports)
        if not paths:
            return
        try:
            await self.share.share_files(
                [ft.ShareFile(path=str(p), mime_type="image/jpeg", name=p.name) for p in paths]
            )
            self.session.clear_exports()
            self.session.notify()
        except Exception as exc:
            self.toast(f"调起分享失败：{exc}", error=True)
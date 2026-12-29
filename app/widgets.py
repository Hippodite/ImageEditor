"""页面里反复出现的零件：图片条、空状态、提示条。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import flet as ft

from . import theme
from .context import AppCtx
from .core import preview

_thumb_cache: dict[tuple[str, float], str] = {}


def thumb_uri(path: Path, side: int = 160) -> Optional[str]:
    key = (str(path), path.stat().st_mtime if path.exists() else 0.0)
    if key in _thumb_cache:
        return _thumb_cache[key]
    try:
        uri = preview.thumbnail_uri(path, side=side)
        _thumb_cache[key] = uri
        return uri
    except Exception:
        return None


class ImageStrip:
    """顶部图片条：缩略图 + 文件名 + 张数 + 选择/翻页。"""

    def __init__(self, ctx: AppCtx, multiple: bool = True, hint: str = "点右侧选择照片"):
        self.ctx = ctx
        self.multiple = multiple
        self.hint = hint

        self.image = ft.Image(src="", width=54, height=54, fit=ft.BoxFit.COVER,
                              border_radius=10, visible=False)
        self.placeholder = ft.Container(
            width=54, height=54, bgcolor=theme.SURFACE_ALT,
            border=ft.Border.all(1, theme.LINE), border_radius=10,
            alignment=ft.Alignment.CENTER,
            content=ft.Icon(ft.Icons.PHOTO, size=22, color=theme.MUTED),
        )
        self.name = ft.Text("还没有选图片", size=14, weight=ft.FontWeight.W_500,
                            color=theme.INK, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
        self.meta = ft.Text(hint, size=12, color=theme.MUTED, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS)

        self.prev_btn = ft.IconButton(ft.Icons.CHEVRON_LEFT, icon_size=18,
                                      icon_color=theme.INK_SOFT, visible=False,
                                      padding=4, on_click=lambda e: self._step(-1))
        self.next_btn = ft.IconButton(ft.Icons.CHEVRON_RIGHT, icon_size=18,
                                      icon_color=theme.INK_SOFT, visible=False,
                                      padding=4, on_click=lambda e: self._step(1))

        self.control = ft.Container(
            bgcolor=theme.SURFACE,
            border=ft.Border.all(1, theme.LINE),
            border_radius=theme.RADIUS_CARD,
            padding=12,
            content=ft.Row(
                [
                    ft.Stack([self.placeholder, self.image], width=54, height=54),
                    ft.Column([self.name, self.meta], spacing=2, expand=True),
                    self.prev_btn,
                    self.next_btn,
                    theme.quiet_button("选择", icon=ft.Icons.ADD_PHOTO_ALTERNATE,
                                       on_click=self._pick),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )
        ctx.session.subscribe(self.refresh)
        self.refresh()

    # ---------- 交互 ----------
    async def _pick(self, _event=None):
        paths = await self.ctx.pick(self.multiple)
        if not paths:
            return
        if self.multiple:
            self.ctx.session.set_files(paths)
        else:
            self.ctx.session.set_files(paths[:1])

    def _step(self, delta: int):
        self.ctx.session.step(delta)

    # ---------- 刷新 ----------
    def refresh(self) -> None:
        session = self.ctx.session
        current = session.current
        if current is None:
            self.image.visible = False
            self.placeholder.visible = True
            self.name.value = "还没有选图片"
            self.meta.value = self.hint
            self.prev_btn.visible = False
            self.next_btn.visible = False
        else:
            uri = thumb_uri(current)
            if uri:
                self.image.src = uri
                self.image.visible = True
                self.placeholder.visible = False
            else:
                self.image.visible = False
                self.placeholder.visible = True
            info = session.info(current)
            self.name.value = current.name
            bits = []
            if session.count > 1:
                bits.append(f"第 {session.index + 1} / {session.count} 张")
            if info and info.width:
                bits.append(f"{info.width}×{info.height}")
            if info and info.format:
                bits.append(info.format)
            self.meta.value = " · ".join(bits) if bits else self.hint
            self.prev_btn.visible = session.count > 1
            self.next_btn.visible = session.count > 1
        self._safe_update()

    def _safe_update(self) -> None:
        try:
            self.control.update()
        except Exception:
            pass


def empty_state(icon: str, text: str, sub: str = "") -> ft.Container:
    children = [ft.Icon(icon, size=40, color=theme.ACCENT_LINE),
                ft.Text(text, size=14, color=theme.MUTED, text_align=ft.TextAlign.CENTER)]
    if sub:
        children.append(ft.Text(sub, size=12, color=theme.MUTED, text_align=ft.TextAlign.CENTER))
    return ft.Container(
        padding=28,
        alignment=ft.Alignment.CENTER,
        content=ft.Column(children, spacing=8, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
    )


def status_line(text: str = "", error: bool = False) -> ft.Text:
    return ft.Text(text, size=12, color=theme.WARN if error else theme.MUTED,
                   max_lines=3, overflow=ft.TextOverflow.ELLIPSIS)
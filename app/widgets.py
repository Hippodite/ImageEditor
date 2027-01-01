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
    """顶部图片条：缩略图 + 文件名 + 张数 + 选择/翻页。

    两种形态：
    * 电脑版（文件面板常驻窗口左侧）：这里只显示当前图片信息和左右翻页；
    * 手机版：点「选择」选完图片后，图片条原地展开成文件列表且不会收起，
      点列表里任意一张就能切到下一张继续编辑，再点右上角箭头可收起/展开。
    """

    def __init__(self, ctx: AppCtx, multiple: bool = True, hint: str = "点右侧选择照片"):
        self.ctx = ctx
        self.multiple = multiple
        self.hint = hint
        self.docked = ctx.file_panel_docked
        self.expanded = False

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
        self.select_btn = theme.quiet_button("选择", icon=ft.Icons.ADD_PHOTO_ALTERNATE,
                                             on_click=self._pick)
        self.select_btn.visible = not self.docked
        self.toggle_btn = ft.IconButton(ft.Icons.EXPAND_MORE, icon_size=18,
                                        icon_color=theme.INK_SOFT, tooltip="展开 / 收起文件列表",
                                        padding=4, on_click=self._toggle, visible=False)

        title_col = ft.Column([self.name, self.meta], spacing=2, tight=True)
        if self.docked:
            title_holder: ft.Control = ft.Container(content=title_col, expand=True)
        else:
            # 手机版点标题区域也能展开 / 收起
            title_holder = ft.Container(
                expand=True,
                content=ft.GestureDetector(content=title_col, on_tap=self._toggle),
            )

        header = ft.Row(
            [
                ft.Stack([self.placeholder, self.image], width=54, height=54),
                title_holder,
                self.prev_btn,
                self.next_btn,
                self.select_btn,
                self.toggle_btn,
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        # 手机版展开后的文件列表（在原选择文件区域里展开，不遮挡页面）
        self.list_box = ft.Column(spacing=4, tight=True)
        self.list_holder = ft.Container(
            visible=False,
            padding=ft.Padding.only(top=8),
            border=ft.Border.only(top=ft.BorderSide(1, theme.LINE)),
            content=self.list_box,
        )

        self.control = ft.Container(
            bgcolor=theme.SURFACE,
            border=ft.Border.all(1, theme.LINE),
            border_radius=theme.RADIUS_CARD,
            padding=12,
            content=ft.Column([header, self.list_holder], spacing=0, tight=True),
        )
        ctx.session.subscribe(self.refresh)
        self.refresh()

    # ---------- 交互 ----------
    async def _pick(self, _event=None):
        paths = await self.ctx.pick(self.multiple)
        if not paths:
            return
        if self.docked:
            self.ctx.session.add_files(list(paths))
            return
        # 手机版：选完一个文件后列表保持展开（不关闭），方便随时点下一个文件编辑
        self.expanded = True
        if self.multiple:
            self.ctx.session.set_files(paths)
        else:
            self.ctx.session.set_files(paths[:1])
        self.refresh()

    def _toggle(self, _event=None):
        if self.docked:
            return
        self.expanded = not self.expanded
        self.refresh()

    def _select(self, index: int):
        self.ctx.session.select_index(index)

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

        if self.docked:
            self.list_holder.visible = False
            self.toggle_btn.visible = False
        else:
            self.toggle_btn.visible = bool(session.files)
            self.toggle_btn.icon = ft.Icons.EXPAND_LESS if self.expanded else ft.Icons.EXPAND_MORE
            self.list_holder.visible = self.expanded
            if self.expanded:
                self._paint_list()
        self._safe_update()

    def _paint_list(self) -> None:
        session = self.ctx.session
        rows: list[ft.Control] = []
        files = session.files[:200]
        if not files:
            rows.append(ft.Container(
                padding=ft.Padding.symmetric(vertical=6, horizontal=4),
                content=theme.note("点「选择」挑选图片；选完后这里会一直展开，"
                                   "点任意一行即可切换当前编辑的图片。"),
            ))
        for index, path in enumerate(files):
            selected = index == session.index
            uri = thumb_uri(path, 72)
            thumb: ft.Control
            if uri:
                thumb = ft.Image(src=uri, width=36, height=36, fit=ft.BoxFit.COVER,
                                 border_radius=8)
            else:
                thumb = ft.Container(
                    width=36, height=36, bgcolor=theme.SURFACE_ALT,
                    border=ft.Border.all(1, theme.LINE), border_radius=8,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Icon(ft.Icons.PHOTO, size=16, color=theme.MUTED),
                )
            row_body = ft.Container(
                padding=ft.Padding.symmetric(horizontal=6, vertical=5),
                bgcolor=theme.ACCENT_SOFT if selected else None,
                border=ft.Border.all(1, theme.ACCENT_LINE) if selected else None,
                border_radius=10,
                content=ft.Row(
                    [
                        thumb,
                        ft.Text(path.name, size=12.5, expand=True, max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                color=theme.ACCENT if selected else theme.INK_SOFT,
                                weight=ft.FontWeight.W_600 if selected else ft.FontWeight.W_400),
                        ft.Icon(ft.Icons.EDIT if selected else ft.Icons.CHEVRON_RIGHT,
                                size=16, color=theme.ACCENT if selected else theme.MUTED),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            )
            rows.append(ft.GestureDetector(
                content=row_body,
                on_tap=lambda _e, idx=index: self._select(idx),
            ))
        if session.count > len(files):
            rows.append(ft.Container(
                padding=ft.Padding.only(top=2, left=4),
                content=theme.note(f"共 {session.count} 张，为保持流畅只列出前 {len(files)} 张（可用左右箭头逐张切换）。"),
            ))
        self.list_box.controls = rows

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

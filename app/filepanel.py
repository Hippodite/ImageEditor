"""桌面版左侧常驻文件面板：选文件夹 / 添加图片 / 点一下切一张，面板一直开着。

手机版不用这个组件：它把顶部的图片条原地展开成同样的文件列表（见 widgets.ImageStrip）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import flet as ft

from . import theme
from .context import FILE_PANEL_WIDTH, AppCtx
from .session import IMAGE_SUFFIXES
from .widgets import thumb_uri

#: 一个文件夹最多列这么多张，避免超大相册一眼卡住
MAX_FOLDER_FILES = 500


class FilePanel:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session
        self.folder_name = ""
        self.truncated = False
        self._thumb_seq = 0

        self.folder_text = ft.Text("还没有打开文件夹", size=11.5, color=theme.MUTED,
                                   max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
        self.count_text = theme.note("")
        self.open_btn = theme.secondary("打开文件夹", icon=ft.Icons.FOLDER_OPEN,
                                        on_click=self._on_open, expand=True)
        self.add_btn = theme.secondary("添加图片", icon=ft.Icons.ADD_PHOTO_ALTERNATE,
                                       on_click=self._on_add, expand=True)
        self.refresh_btn = theme.icon_action(ft.Icons.REFRESH, "重新读取当前文件夹",
                                             self._on_refresh, size=18)
        self.clear_btn = theme.icon_action(ft.Icons.CLEAR_ALL, "清空列表",
                                           self._on_clear, size=18)
        self.rows_box = ft.Column(spacing=4, tight=True, scroll=ft.ScrollMode.AUTO,
                                  expand=True)

        header = ft.Row(
            [theme.label("文件"), ft.Container(expand=True), self.refresh_btn, self.clear_btn],
            spacing=2,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self.control = ft.Container(
            width=FILE_PANEL_WIDTH,
            bgcolor=theme.SURFACE,
            border=ft.Border.only(right=ft.BorderSide(1, theme.LINE)),
            padding=ft.Padding.symmetric(horizontal=10, vertical=12),
            content=ft.Column(
                [
                    header,
                    self.folder_text,
                    # 按钮必须放进 Row：直接放在 Column 里即使 expand=True 也会被纵向拉高
                    ft.Row([self.open_btn], spacing=0),
                    ft.Row([self.add_btn], spacing=0),
                    theme.hairline(),
                    self.rows_box,
                    self.count_text,
                ],
                spacing=8,
                expand=True,
            ),
        )

        ctx.session.subscribe(self.refresh)
        # 上次浏览过的文件夹：重新打开软件（或切换深浅色重建界面）时自动接着列出来
        if self.session.count == 0 and ctx.prefs.last_folder:
            folder = Path(ctx.prefs.last_folder)
            if folder.is_dir():
                self.load_folder(folder, remember=False)
        self.refresh()

    # ---------------------------------------------------------------- 打开 / 追加
    async def _on_open(self, _event=None) -> None:
        folder = await self.ctx.pick_folder()
        if folder is not None:
            self.load_folder(folder, remember=True)

    def load_folder(self, folder: Path, remember: bool = True) -> int:
        """把文件夹里的图片全部读进列表（面板保持打开，点哪张切哪张）。"""
        folder = Path(folder)
        if not folder.is_dir():
            self.ctx.toast(f"文件夹不存在：{folder}", error=True)
            return 0
        try:
            paths = sorted(
                (item for item in folder.iterdir()
                 if item.is_file() and item.suffix.lower() in IMAGE_SUFFIXES),
                key=lambda item: item.name.lower(),
            )
        except Exception as exc:
            self.ctx.toast(f"读取文件夹失败：{exc}", error=True)
            return 0
        self.folder_name = folder.name or str(folder)
        self.truncated = len(paths) > MAX_FOLDER_FILES
        if self.truncated:
            paths = paths[:MAX_FOLDER_FILES]
        if not paths:
            self.ctx.toast("这个文件夹里没有可用的图片", error=True)
            self.folder_text.value = f"文件夹：{self.folder_name}（没有图片）"
            self._safe_update(self.folder_text)
            return 0
        if remember:
            self.ctx.prefs.last_folder = str(folder)
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None:
                loop.create_task(self.ctx.prefs.set_last_folder(str(folder)))
        self.session.set_files(paths)
        return len(paths)

    async def _on_add(self, _event=None) -> None:
        paths = await self.ctx.pick(multiple=True)
        if not paths:
            return
        added = self.session.add_files(paths)
        if added == 0:
            self.ctx.toast("选的图片已经在列表里了")
        else:
            self.ctx.toast(f"已添加 {added} 张，点列表任意一张即可切换编辑")

    def _on_refresh(self, _event=None) -> None:
        folder = self.ctx.prefs.last_folder
        if folder and Path(folder).is_dir():
            self.load_folder(Path(folder), remember=False)
        else:
            self.ctx.toast("还没有打开过文件夹")

    def _on_clear(self, _event=None) -> None:
        self.session.clear()

    def _select(self, index: int) -> None:
        if index != self.session.index:
            self.session.select_index(index)

    # ---------------------------------------------------------------- 刷新列表
    def refresh(self) -> None:
        self._thumb_seq += 1
        seq = self._thumb_seq
        session = self.session
        files = session.files
        current_index = session.index

        if self.folder_name:
            suffix = "（超过 500 张，只列前 500 张）" if self.truncated else ""
            self.folder_text.value = f"文件夹：{self.folder_name}{suffix}"
        elif files:
            self.folder_text.value = "已添加的图片"
        else:
            self.folder_text.value = "还没有打开文件夹"
        self.count_text.value = f"共 {len(files)} 张 · 点一下切换编辑" if files else ""

        rows: list[ft.Control] = []
        pending_thumbs: list[tuple[Path, ft.Image, ft.Container]] = []
        if not files:
            rows.append(ft.Container(
                padding=ft.Padding.symmetric(horizontal=4, vertical=10),
                content=ft.Column(
                    [
                        ft.Icon(ft.Icons.PHOTO_LIBRARY_OUTLINED, size=30,
                                color=theme.ACCENT_LINE),
                        theme.note("点「打开文件夹」选一个图片文件夹，"
                                   "或「添加图片」挑几张；点列表里的图片就能切换编辑，"
                                   "这个面板会一直开着。"),
                    ],
                    spacing=6,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ))
        else:
            for index, path in enumerate(files):
                selected = index == current_index
                image = ft.Image(src="", width=40, height=40, fit=ft.BoxFit.COVER,
                                 border_radius=8, visible=False)
                placeholder = ft.Container(
                    width=40, height=40, bgcolor=theme.SURFACE_ALT,
                    border=ft.Border.all(1, theme.LINE), border_radius=8,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Icon(ft.Icons.PHOTO, size=18, color=theme.MUTED),
                )
                name = ft.Text(path.name, size=12.5,
                               weight=ft.FontWeight.W_600 if selected else ft.FontWeight.W_400,
                               color=theme.ACCENT if selected else theme.INK_SOFT,
                               max_lines=2, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
                number = ft.Text(f"{index + 1}", size=10.5,
                                 color=theme.ACCENT if selected else theme.MUTED)
                row_body = ft.Container(
                    padding=ft.Padding.symmetric(horizontal=6, vertical=5),
                    bgcolor=theme.ACCENT_SOFT if selected else None,
                    border=ft.Border.all(1, theme.ACCENT_LINE) if selected else None,
                    border_radius=10,
                    content=ft.Row(
                        [ft.Stack([placeholder, image], width=40, height=40),
                         name, number],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                )
                rows.append(ft.GestureDetector(
                    content=row_body,
                    tooltip=str(path),
                    on_tap=lambda _e, idx=index: self._select(idx),
                ))
                pending_thumbs.append((path, image, placeholder))

        self.rows_box.controls = rows
        self._safe_update(self.rows_box)
        self._safe_update(self.folder_text)
        self._safe_update(self.count_text)
        if pending_thumbs:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None:
                loop.create_task(self._fill_thumbs(seq, pending_thumbs))

    async def _fill_thumbs(self, seq: int, items) -> None:
        """缩略图分批在后台生成，不卡界面；列表换了就自动停下。"""
        for index, (path, image, placeholder) in enumerate(items):
            if seq != self._thumb_seq:
                return
            try:
                uri = await asyncio.to_thread(thumb_uri, path, 96)
            except Exception:
                uri = None
            if seq != self._thumb_seq:
                return
            if uri:
                image.src = uri
                image.visible = True
                placeholder.visible = False
                self._safe_update(image)
                self._safe_update(placeholder)
            if index % 4 == 3:
                await asyncio.sleep(0)

    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

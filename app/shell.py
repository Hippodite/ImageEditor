"""外壳：左侧常驻的图标目录 + 右侧页面容器。

目录只有图标（鼠标悬停有名字提示），长按可以拖动换顺序；
左上角第一个按钮是深浅色切换，不占用任何文字位置。
电脑版在图标栏右侧还有一块常驻文件面板（FilePanel），和页面并排显示不遮挡。
"""

from __future__ import annotations

import asyncio

import flet as ft

from . import theme
from .context import AppCtx
from .features import Feature, resolve_order
from .filepanel import FilePanel


class Shell:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.page = ctx.page

        self.features: list[Feature] = resolve_order(ctx.prefs.order)
        self.views: dict[str, ft.Control] = {}
        for feature in self.features:
            self.views[feature.id] = feature.build(ctx)

        self.current_id = self.features[0].id

        self.rail_boxes: dict[str, ft.Container] = {}
        self.rail_icons: dict[str, ft.Icon] = {}

        self.theme_btn = ft.IconButton(
            icon=ft.Icons.LIGHT_MODE if ctx.prefs.dark_mode else ft.Icons.DARK_MODE,
            icon_size=20,
            icon_color=theme.INK_SOFT,
            tooltip="切换浅色 / 深色",
            on_click=self._toggle_theme,
            padding=0,
        )

        self.rail_holder = ft.Container(
            width=ctx.rail_width,
            bgcolor=theme.SURFACE,
            border=ft.Border.only(right=ft.BorderSide(1, theme.LINE)),
            content=self._build_rail(),
        )

        # 电脑版：文件选择面板常驻在图标栏右侧、页面左侧，和页面并排显示不遮挡
        self.file_panel = FilePanel(ctx) if ctx.file_panel_docked else None

        self.view_box = ft.Container(
            content=self.views[self.current_id],
            width=None,
        )
        self.host = ft.Container(
            content=self.view_box,
            expand=True,
            alignment=ft.Alignment.TOP_CENTER,
            padding=ft.Padding.only(left=theme.PAD_PAGE, top=14,
                                    right=theme.PAD_PAGE, bottom=10),
        )

        self.export_text = ft.Text("", size=12.5, color=theme.INK_SOFT)
        self.export_btn = theme.primary("保存到相册", icon=ft.Icons.IOS_SHARE,
                                        on_click=self._on_save, expand=False)
        self.export_bar = ft.Container(
            visible=False,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            bgcolor=theme.SURFACE,
            border=ft.Border.only(top=ft.BorderSide(1, theme.LINE)),
            content=ft.Row(
                [ft.Icon(ft.Icons.SAVE_ALT, size=18, color=theme.ACCENT),
                 self.export_text,
                 ft.Container(expand=True),
                 self.export_btn],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        self.content = ft.Column([self.host, self.export_bar], spacing=0, expand=True)

        columns: list[ft.Control] = [self.rail_holder]
        if self.file_panel is not None:
            columns.append(self.file_panel.control)
        columns.append(self.content)
        self.control = ft.Row(
            columns,
            spacing=0,
            expand=True,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        )

        self.ctx.session.subscribe(self._on_session_change)
        self._on_session_change()
        self._fit_view()

    # ---------------------------------------------------------------- 尺寸
    def _fit_view(self) -> None:
        """宽屏上别把内容拉满，居中留一条阅读宽度。"""
        available = self.ctx.content_width
        self.view_box.width = min(560, max(260, available))
        self._safe_update(self.view_box)

    # ---------------------------------------------------------------- 功能目录
    def feature(self, feature_id: str) -> Feature:
        for item in self.features:
            if item.id == feature_id:
                return item
        return self.features[0]

    def _build_rail(self) -> ft.Control:
        self.rail_boxes.clear()
        self.rail_icons.clear()
        items = [self._rail_item(feature) for feature in self.features]
        pad_x = max(0, (self.ctx.rail_width - 44) // 2)
        return ft.Column(
            [
                ft.Container(
                    content=ft.Row([self.theme_btn], alignment=ft.MainAxisAlignment.CENTER),
                    padding=ft.Padding.only(top=12, bottom=8),
                ),
                ft.Container(height=1, bgcolor=theme.LINE,
                             margin=ft.Margin.symmetric(horizontal=14)),
                ft.ReorderableListView(
                    controls=items,
                    spacing=6,
                    padding=ft.Padding.only(left=pad_x, top=12, right=pad_x, bottom=12),
                    show_default_drag_handles=False,
                    on_reorder=self._on_reorder,
                    expand=True,
                ),
            ],
            expand=True,
            spacing=0,
        )

    def _rail_item(self, feature: Feature) -> ft.Control:
        selected = feature.id == self.current_id
        icon = ft.Icon(feature.icon, size=21,
                       color=theme.ACCENT if selected else theme.MUTED)
        box = ft.Container(
            key=feature.id,
            width=44,
            height=44,
            border_radius=12,
            bgcolor=theme.ACCENT_SOFT if selected else None,
            ink=False,
            alignment=ft.Alignment.CENTER,
            tooltip=feature.title,
            content=icon,
        )
        self.rail_boxes[feature.id] = box
        self.rail_icons[feature.id] = icon
        # 用 GestureDetector 接点击：Container 自带的点击会有水波纹，
        # 选中态刷新时容易留下色斑，这里绕开它。
        return ft.ReorderableDragHandle(
            key=f"handle-{feature.id}",
            content=ft.GestureDetector(
                key=f"tap-{feature.id}",
                content=box,
                on_tap=lambda e, fid=feature.id: self._select(fid),
            ),
        )

    def _on_reorder(self, event) -> None:
        old = getattr(event, "old_index", None)
        new = getattr(event, "new_index", None)
        if old is None or new is None or old == new:
            return
        order = list(self.features)
        item = order.pop(old)
        order.insert(new, item)
        self.features = order
        asyncio.create_task(self.ctx.prefs.set_order([f.id for f in order]))
        self._refresh_rail()

    def _refresh_rail(self) -> None:
        self.rail_holder.content = self._build_rail()
        self._safe_update(self.rail_holder)
        self._fit_view()

    def _toggle_theme(self, _event=None) -> None:
        dark = not self.ctx.prefs.dark_mode
        self.ctx.prefs.dark_mode = dark      # 先改内存值，界面刷新时读到的才是新状态
        asyncio.create_task(self.ctx.prefs.set_dark(dark))
        if self.ctx.on_theme_change is not None:
            self.ctx.on_theme_change(dark)

    def sync_theme_icon(self) -> None:
        """深浅色切换后，把左上角按钮换成"另一个模式"的符号。"""
        self.theme_btn.icon = ft.Icons.LIGHT_MODE if self.ctx.prefs.dark_mode else ft.Icons.DARK_MODE
        self.theme_btn.icon_color = theme.INK_SOFT
        self._safe_update(self.theme_btn)

    def _select(self, feature_id: str) -> None:
        if feature_id == self.current_id:
            return
        self.current_id = feature_id
        feature = self.feature(feature_id)
        self.view_box.content = self.views[feature_id]
        self._paint_rail_selection()
        self._safe_update(self.view_box)
        try:
            feature.on_show()
        except Exception:
            pass

    def _paint_rail_selection(self) -> None:
        """只改样式，不重建目录；所有改动合并成一次刷新，避免整层重绘残留。"""
        for feature in self.features:
            selected = feature.id == self.current_id
            box = self.rail_boxes.get(feature.id)
            icon = self.rail_icons.get(feature.id)
            if box is not None:
                box.bgcolor = theme.ACCENT_SOFT if selected else None
            if icon is not None:
                icon.color = theme.ACCENT if selected else theme.MUTED
        self._safe_update(self.rail_holder)

    # ---------------------------------------------------------------- 待保存条
    def _on_session_change(self) -> None:
        pending = self.ctx.session.pending_exports
        if pending:
            self.export_text.value = f"{len(pending)} 张已处理好，保存到相册"
            self.export_bar.visible = True
        else:
            self.export_bar.visible = False
        self._safe_update(self.export_bar)

    async def _on_save(self, _event=None) -> None:
        await self.ctx.save_pending()

    # ---------------------------------------------------------------- 事件
    def on_resize(self, _event=None) -> None:
        self._fit_view()
        try:
            self.feature(self.current_id).on_resize()
        except Exception:
            pass

    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

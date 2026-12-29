"""裁剪页：比例锁定 + 拖动裁剪框，导出一张新文件（原图不动）。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import cropimage, imagefile, preview
from ..widgets import ImageStrip, empty_state, status_line
from .base import Feature

RATIOS = [("1:1", 1.0), ("9:16", 9 / 16), ("3:4", 3 / 4), ("4:3", 4 / 3), ("自由", None)]
HANDLE = 20        # 角上手柄的显示尺寸
TOUCH = 26         # 手柄命中半径
MIN_DISPLAY = 28   # 裁剪框最小显示尺寸


class CropFeature(Feature):
    id = "crop"
    title = "裁剪"
    icon = ft.Icons.CROP
    hint = "按常用比例裁切"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = CropPage(ctx)
        return self.view.control


class CropPage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session

        self.source: Optional[Path] = None
        self.img_w = 0
        self.img_h = 0
        self.uri = ""
        self.rect = [0.0, 0.0, 1.0, 1.0]      # 图片像素坐标
        self.ratio: Optional[float] = 1.0
        self.ratio_key = "1:1"

        self.scale = 1.0
        self.off_x = 0.0
        self.off_y = 0.0
        self.stage_w = 320
        self.stage_h = 240

        self._drag = None           # ("move",) / ("resize", corner) / None
        self._drag_start_rect = [0, 0, 1, 1]
        self._drag_start = (0.0, 0.0)

        self.strip = ImageStrip(ctx, multiple=True, hint="裁剪只处理当前这一张")

        self.image_layer = ft.Image(src="", left=0, top=0, width=1, height=1, visible=False)
        self.stage = ft.Stack(controls=[], width=self.stage_w, height=self.stage_h)
        self.gesture = ft.GestureDetector(
            content=self.stage,
            on_pan_start=self._on_pan_start,
            on_pan_update=self._on_pan_update,
            on_pan_end=self._on_pan_end,
        )
        self.stage_host = ft.Container(
            content=self.gesture,
            bgcolor=theme.STAGE,
            border_radius=theme.RADIUS_CARD,
            alignment=ft.Alignment.CENTER,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )

        self.chips: dict[str, ft.Container] = {}
        chip_row = []
        for key, value in RATIOS:
            chip = theme.chip(key, key == ctx.prefs.crop_ratio,
                              on_click=lambda e, k=key, v=value: self._set_ratio(k, v),
                              width=66)
            self.chips[key] = chip
            chip_row.append(chip)

        self.size_text = theme.body("—", size=13)
        self.reset_btn = theme.quiet_button("重置框", icon=ft.Icons.RESTART_ALT,
                                            on_click=self._reset_rect)
        self.save_btn = theme.primary("另存裁剪副本", icon=ft.Icons.SAVE_ALT,
                                      on_click=self._on_save)
        self.status = status_line()

        self.control = ft.Column(
            [
                self.strip.control,
                theme.panel(ft.Column([self.stage_host], spacing=0, tight=True),
                            padding=10, spacing=0),
                ft.Row(chip_row, spacing=8, scroll=ft.ScrollMode.AUTO),
                ft.Row([self.size_text, ft.Container(expand=True), self.reset_btn],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([self.save_btn]),
                self.status,
                theme.note("导出为 JPEG 新文件，原图保持不变；文件名带裁剪后的尺寸。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.session.subscribe(self.refresh)
        self._apply_ratio_from_prefs()
        self.refresh()

    # ---------------------------------------------------------------- 数据
    def _apply_ratio_from_prefs(self) -> None:
        key = self.ctx.prefs.crop_ratio
        for name, value in RATIOS:
            if name == key:
                self.ratio_key, self.ratio = name, value
                break

    def refresh(self) -> None:
        current = self.session.current
        if current != self.source:
            self.source = current
            self.uri = ""
            self.rect = [0, 0, 1, 1]

        if self.source is None:
            self.img_w = self.img_h = 0
            self._render()
            self._update_size_text()
            return

        try:
            self.img_w, self.img_h = preview.display_size(self.source)
        except Exception:
            self.img_w = self.img_h = 0
            self._render()
            self.status.value = "这张图片打不开，换一张试试"
            self.status.color = theme.WARN
            self._safe_update(self.status)
            return

        if not self.uri:
            try:
                self.uri = preview.data_uri(self.source, max_side=1200)
            except Exception:
                self.uri = ""
        self._reset_rect()
        self._render()

    def _reset_rect(self, _event=None) -> None:
        if not self.img_w or not self.img_h:
            return
        ratio = self.ratio or (self.img_w / self.img_h)
        width = self.img_w * 0.9
        height = width / ratio
        if height > self.img_h * 0.9:
            height = self.img_h * 0.9
            width = height * ratio
        self.rect = [(self.img_w - width) / 2, (self.img_h - height) / 2, width, height]
        self._render()

    def _set_ratio(self, key: str, value: Optional[float]) -> None:
        self.ratio_key, self.ratio = key, value
        for name, chip in self.chips.items():
            selected = name == key
            chip.bgcolor = theme.ACCENT_SOFT if selected else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if selected else theme.LINE)
            chip.content.color = theme.ACCENT if selected else theme.INK_SOFT
            chip.content.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_400
            self._safe_update(chip)
        asyncio.create_task(self.ctx.prefs.set_ratio(key))

        if not self.img_w or not self.img_h:
            return
        # 以当前框的中心为准套用新比例
        cx = self.rect[0] + self.rect[2] / 2
        cy = self.rect[1] + self.rect[3] / 2
        ratio = self.ratio or (self.img_w / self.img_h)
        width = self.rect[2]
        height = width / ratio
        if height > self.img_h:
            height = self.img_h
            width = height * ratio
        self.rect = [max(0, min(self.img_w - width, cx - width / 2)),
                     max(0, min(self.img_h - height, cy - height / 2)),
                     width, height]
        self._render()

    # ---------------------------------------------------------------- 布局
    def _relayout(self) -> None:
        avail = max(240, self.ctx.content_width - 44)
        stage_w = min(avail, 460)
        if not self.img_w or not self.img_h:
            self.stage_w, self.stage_h = stage_w, 200
            self.scale = 1.0
            self.off_x = self.off_y = 0.0
            return

        image_ratio = self.img_w / self.img_h
        if image_ratio >= 1:
            stage_h = max(170, int(stage_w / image_ratio))
        else:
            stage_h = min(int(stage_w / image_ratio), int(stage_w * 1.45))
        stage_h = max(170, stage_h)

        self.stage_w, self.stage_h = stage_w, stage_h
        self.scale = min(stage_w / self.img_w, stage_h / self.img_h)
        disp_w = self.img_w * self.scale
        disp_h = self.img_h * self.scale
        self.off_x = (stage_w - disp_w) / 2
        self.off_y = (stage_h - disp_h) / 2

    def _display_rect(self):
        x, y, w, h = self.rect
        return (self.off_x + x * self.scale,
                self.off_y + y * self.scale,
                w * self.scale,
                h * self.scale)

    def _render(self) -> None:
        self._relayout()
        self.stage.width = self.stage_w
        self.stage.height = self.stage_h

        if not self.img_w or not self.uri:
            self.stage.controls = [ft.Container(
                width=self.stage_w, height=self.stage_h,
                alignment=ft.Alignment.CENTER,
                content=empty_state(ft.Icons.CROP_FREE, "还没有可裁剪的图片",
                                    "在上面选择一张照片"),
            )]
            self._safe_update(self.stage)
            return

        self.image_layer.left = self.off_x
        self.image_layer.top = self.off_y
        self.image_layer.width = self.img_w * self.scale
        self.image_layer.height = self.img_h * self.scale
        self.image_layer.src = self.uri
        self.image_layer.visible = True

        rx, ry, rw, rh = self._display_rect()
        dim = "#A6000000"
        controls: list[ft.Control] = [self.image_layer]

        def block(left, top, width, height, color=dim):
            return ft.Container(left=left, top=top, width=max(0, width), height=max(0, height),
                                bgcolor=color)

        controls.append(block(0, 0, self.stage_w, ry))
        controls.append(block(0, ry + rh, self.stage_w, self.stage_h - ry - rh))
        controls.append(block(0, ry, rx, rh))
        controls.append(block(rx + rw, ry, self.stage_w - rx - rw, rh))

        controls.append(ft.Container(
            left=rx, top=ry, width=rw, height=rh,
            border=ft.Border.all(1.5, "#FFFFFF"),
            content=ft.Stack(controls=[
                ft.Container(left=rw / 3, top=0, width=1, height=rh, bgcolor="#66FFFFFF"),
                ft.Container(left=rw * 2 / 3, top=0, width=1, height=rh, bgcolor="#66FFFFFF"),
                ft.Container(left=0, top=rh / 3, width=rw, height=1, bgcolor="#66FFFFFF"),
                ft.Container(left=0, top=rh * 2 / 3, width=rw, height=1, bgcolor="#66FFFFFF"),
            ], width=rw, height=rh),
        ))

        for cx, cy in self._corners(rx, ry, rw, rh):
            controls.append(ft.Container(
                left=cx - HANDLE / 2, top=cy - HANDLE / 2,
                width=HANDLE, height=HANDLE,
                bgcolor="#FFFFFF",
                border=ft.Border.all(1, "#1F1F1B"),
                border_radius=HANDLE / 2,
            ))

        self.stage.controls = controls
        self._safe_update(self.stage)
        self._update_size_text()

    def _corners(self, rx, ry, rw, rh):
        return [(rx, ry), (rx + rw, ry), (rx, ry + rh), (rx + rw, ry + rh)]

    def _update_size_text(self) -> None:
        if not self.img_w:
            self.size_text.value = "还没有选图片"
        else:
            self.size_text.value = f"输出 {int(round(self.rect[2]))} × {int(round(self.rect[3]))} px"
        self._safe_update(self.size_text)

    # ---------------------------------------------------------------- 拖拽
    def _point(self, event):
        pos = getattr(event, "local_position", None)
        if pos is None:
            return 0.0, 0.0
        return float(getattr(pos, "x", 0.0)), float(getattr(pos, "y", 0.0))

    def _on_pan_start(self, event) -> None:
        if not self.img_w:
            return
        x, y = self._point(event)
        rx, ry, rw, rh = self._display_rect()
        self._drag_start_rect = list(self.rect)
        self._drag_start = (x, y)
        self._drag = None

        for index, (cx, cy) in enumerate(self._corners(rx, ry, rw, rh)):
            if abs(x - cx) <= TOUCH and abs(y - cy) <= TOUCH:
                self._drag = ("resize", index)
                return
        if rx <= x <= rx + rw and ry <= y <= ry + rh:
            self._drag = ("move", 0)
            return
        # 点在框外：把框移到手指位置
        self._drag = ("move", 0)
        width, height = self._drag_start_rect[2], self._drag_start_rect[3]
        self.rect = [x / self.scale - width / 2, y / self.scale - height / 2, width, height]
        self._drag_start_rect = list(self.rect)
        self._render()

    def _on_pan_update(self, event) -> None:
        if not self.img_w or not self._drag:
            return
        x, y = self._point(event)
        dx = (x - self._drag_start[0]) / self.scale
        dy = (y - self._drag_start[1]) / self.scale
        start = self._drag_start_rect

        if self._drag[0] == "move":
            new_x = min(max(0.0, start[0] + dx), max(0.0, self.img_w - start[2]))
            new_y = min(max(0.0, start[1] + dy), max(0.0, self.img_h - start[3]))
            self.rect = [new_x, new_y, start[2], start[3]]
        else:
            self.rect = self._resize(start, self._drag[1], dx, dy)
        self._render()

    def _resize(self, start, corner: int, dx: float, dy: float):
        x, y, w, h = start
        left, top, right, bottom = x, y, x + w, y + h

        if corner in (0, 2):
            left = x + dx
        else:
            right = x + w + dx
        if corner in (0, 1):
            top = y + dy
        else:
            bottom = y + h + dy

        min_size = max(12.0, MIN_DISPLAY / max(self.scale, 0.001))

        if self.ratio:
            anchor_x = right if corner in (0, 2) else left
            anchor_y = bottom if corner in (0, 1) else top
            width = abs((left if corner in (0, 2) else right) - anchor_x)
            height = abs((top if corner in (0, 1) else bottom) - anchor_y)
            if width >= height * self.ratio:
                height = width / self.ratio
            else:
                width = height * self.ratio
            width = max(min_size, width)
            height = width / self.ratio
            # 不能超出图片
            if corner in (0, 2):
                width = min(width, anchor_x)
            else:
                width = min(width, self.img_w - anchor_x)
            height = width / self.ratio
            if corner in (0, 1):
                height = min(height, anchor_y)
            else:
                height = min(height, self.img_h - anchor_y)
            width = height * self.ratio

            left = anchor_x - width if corner in (0, 2) else anchor_x
            top = anchor_y - height if corner in (0, 1) else anchor_y
            return [left, top, width, height]

        # 自由比例
        left = min(left, right - min_size)
        top = min(top, bottom - min_size)
        left = max(0.0, left)
        top = max(0.0, top)
        right = min(float(self.img_w), max(right, left + min_size))
        bottom = min(float(self.img_h), max(bottom, top + min_size))
        return [left, top, right - left, bottom - top]

    def _on_pan_end(self, _event) -> None:
        self._drag = None
        self._update_size_text()

    # ---------------------------------------------------------------- 导出
    async def _on_save(self, _event=None) -> None:
        if not self.source or not self.img_w:
            self.ctx.toast("先选一张图片")
            return

        x, y, w, h = [int(round(v)) for v in self.rect]
        name = cropimage.crop_result_name(self.source.name, w, h)
        folder = self.ctx.export_dir(self.source) if self.ctx.is_android else self.source.parent
        out_path = imagefile.unique_path(Path(folder), name)

        self.save_btn.disabled = True
        self.status.value = "正在裁剪…"
        self.status.color = theme.MUTED
        self._safe_update(self.save_btn)
        self._safe_update(self.status)

        try:
            width, height = await asyncio.to_thread(
                cropimage.crop_copy, self.source, (x, y, w, h), out_path)
        except Exception as exc:
            self.status.value = f"裁剪失败：{exc}"
            self.status.color = theme.WARN
            self.save_btn.disabled = False
            self._safe_update(self.save_btn)
            self._safe_update(self.status)
            return

        self.save_btn.disabled = False
        self._safe_update(self.save_btn)
        self.status.value = f"已另存 {out_path.name}（{width} × {height}）"
        self.status.color = theme.MUTED
        self._safe_update(self.status)

        if self.ctx.is_android:
            self.session.add_exports([out_path])
            self.session.notify()
        self.ctx.toast(f"裁剪完成：{out_path.name}")

    # ---------------------------------------------------------------- 工具
    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

    def on_show(self) -> None:
        self.refresh()

    def on_resize(self) -> None:
        self._render()
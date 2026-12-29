"""AI 修图页：一键抠图（rembg）+ 框选消除（OpenCV 修复）。

所有计算都在本机完成，照片不上传。手机版 APK 里没有装 AI 依赖，
页面会自动改成"请在电脑上使用"的说明，不会报错。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import ai, imagefile, preview
from ..widgets import ImageStrip, empty_state, status_line
from .base import Feature

MIN_SELECTION = 4   # 小于 4px 的框当成误触


class AiFeature(Feature):
    id = "ai"
    title = "AI 修图"
    icon = ft.Icons.AUTO_FIX_HIGH
    hint = "抠图 / 消除"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = AiPage(ctx)
        return self.view.control


class AiPage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session
        # 能力检测要导入 rembg（连带 onnxruntime / numpy / scipy），在打包后的 exe 里首次
        # 导入要十几秒；不能放在启动时——外壳会一次性建好所有页面。所以先按“可用”摆好界面，
        # 等用户真正点开 AI 页（on_show）再做检测并切换成不支持时的说明。
        self.caps: dict = {}
        self.enabled = False
        self._caps_checked = False

        self.source: Optional[Path] = None
        self.img_w = 0
        self.img_h = 0
        self.uri = ""

        self.scale = 1.0
        self.off_x = 0.0
        self.off_y = 0.0
        self.stage_w = 320
        self.stage_h = 200

        self.sel: Optional[list[float]] = None    # 图片像素坐标 [x, y, w, h]
        self._start_img = (0.0, 0.0)
        self._dragging = False

        self.strip = ImageStrip(ctx, multiple=True, hint="只处理当前这一张")

        # ---- 选区舞台 ----
        self.image_layer = ft.Image(src="", left=0, top=0, width=1, height=1, visible=False,
                                    fit=ft.BoxFit.FILL)
        self.sel_box = ft.Container(visible=False, bgcolor="#40FFFFFF",
                                    border=ft.Border.all(1.5, "#FFFFFF"))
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

        # ---- 不支持时的说明（手机版） ----
        self.unsupported = theme.panel(ft.Column(
            [
                ft.Icon(ft.Icons.AUTO_FIX_HIGH, size=36, color=theme.ACCENT_LINE),
                theme.body("AI 修图（抠图 / 消除）只在电脑版提供", size=14),
                theme.note("手机版安装包体积有限，没有内置 AI 模型；"
                           "可以在手机上先用「图片创作 → 证件照」生成标准尺寸照片，"
                           "把照片传到电脑上用电脑版做抠图和消除。"),
            ],
            spacing=8, tight=True))

        # ---- 抠图 ----
        self.cutout_status = status_line()
        self.cutout_btn = theme.primary("一键抠图", icon=ft.Icons.AUTO_FIX_HIGH, on_click=self._on_cutout)
        self.cutout_panel = theme.panel(ft.Column(
            [
                theme.label("AI 抠图（去背景）"),
                theme.body("自动识别主体，背景变成透明，另存为 PNG。适合人像、商品、宠物。", size=13),
                theme.note("首次使用会下载约 168MB 模型到本机，之后每张约 1~3 秒。"),
                ft.Row([self.cutout_btn]),
                self.cutout_status,
            ],
            spacing=10, tight=True))

        # ---- 消除 ----
        self.sel_text = theme.body("还没有框选区域", size=13)
        self.clear_btn = theme.quiet_button("清除选区", icon=ft.Icons.DESELECT, on_click=self._clear_selection)
        self.erase_status = status_line()
        self.erase_btn = theme.primary("消除选区", icon=ft.Icons.AUTO_FIX_NORMAL, on_click=self._on_erase)
        self.erase_panel = theme.panel(ft.Column(
            [
                theme.label("AI 消除（框选修补）"),
                theme.body("在预览图上按住拖一个框，框住要去掉的物体，再点「消除选区」。"
                           "适合路人、水印、电线、杂物。", size=13),
                self.stage_host,
                ft.Row([self.sel_text, ft.Container(expand=True), self.clear_btn],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([self.erase_btn]),
                self.erase_status,
            ],
            spacing=10, tight=True))

        self.control = ft.Column(
            [
                self.strip.control,
                self.unsupported,
                self.cutout_panel,
                self.erase_panel,
                theme.note("全部在本机计算，照片不会上传到任何服务器。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.unsupported.visible = False
        self.session.subscribe(self.refresh)

    def _ensure_caps(self) -> None:
        """第一次点开这一页时才检测 AI 依赖是否齐全。"""
        if self._caps_checked:
            return
        self._caps_checked = True
        self.caps = ai.capabilities() or {}
        self.enabled = bool(self.caps.get("cutout") or self.caps.get("erase"))
        self.cutout_panel.visible = bool(self.caps.get("cutout"))
        self.erase_panel.visible = bool(self.caps.get("erase"))
        self.unsupported.visible = not self.enabled
        self._safe_update(self.cutout_panel)
        self._safe_update(self.erase_panel)
        self._safe_update(self.unsupported)

    # ---------------------------------------------------------------- 数据刷新
    def refresh(self) -> None:
        if not self.enabled:
            return
        current = self.session.current
        if current != self.source:
            self.source = current
            self.uri = ""
            self.sel = None
        if self.source is None:
            self.img_w = self.img_h = 0
            self.uri = ""
            self._render()
            self._update_sel_text()
            return
        try:
            self.img_w, self.img_h = preview.display_size(self.source)
        except Exception:
            self.img_w = self.img_h = 0
            self._render()
            return
        if not self.uri:
            try:
                self.uri = preview.data_uri(self.source, max_side=1000)
            except Exception:
                self.uri = ""
        self._render()
        self._update_sel_text()

    def _show_result(self, out_path: Path) -> None:
        """消除成功后把预览换成结果图。"""
        try:
            self.uri = preview.data_uri(out_path, max_side=1000)
        except Exception:
            return
        self.sel = None
        self._render()

    # ---------------------------------------------------------------- 布局与绘制
    def _relayout(self) -> None:
        avail = max(240, self.ctx.content_width - 64)
        stage_w = min(avail, 450)
        if not self.img_w or not self.img_h:
            self.stage_w, self.stage_h = stage_w, 180
            self.scale = 1.0
            self.off_x = self.off_y = 0.0
            return
        ratio = self.img_w / self.img_h
        if ratio >= 1:
            stage_h = int(stage_w / ratio)
        else:
            stage_h = int(min(stage_w / ratio, stage_w * 1.25))
        stage_h = max(150, min(340, stage_h))
        self.stage_w, self.stage_h = stage_w, stage_h
        self.scale = min(stage_w / self.img_w, stage_h / self.img_h)
        self.off_x = (stage_w - self.img_w * self.scale) / 2
        self.off_y = (stage_h - self.img_h * self.scale) / 2

    def _render(self) -> None:
        self._relayout()
        self.stage.width = self.stage_w
        self.stage.height = self.stage_h
        if not self.img_w or not self.uri:
            self.stage.controls = [ft.Container(
                width=self.stage_w, height=self.stage_h,
                alignment=ft.Alignment.CENTER,
                content=empty_state(ft.Icons.AUTO_FIX_HIGH, "还没有可消除的图片",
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

        if self.sel and self.sel[2] > 0.5 and self.sel[3] > 0.5:
            self.sel_box.left = self.off_x + self.sel[0] * self.scale
            self.sel_box.top = self.off_y + self.sel[1] * self.scale
            self.sel_box.width = max(1.0, self.sel[2] * self.scale)
            self.sel_box.height = max(1.0, self.sel[3] * self.scale)
            self.sel_box.visible = True
        else:
            self.sel_box.visible = False

        self.stage.controls = [self.image_layer, self.sel_box]
        self._safe_update(self.stage)

    def _update_sel_text(self) -> None:
        if self.sel and self.sel[2] >= MIN_SELECTION and self.sel[3] >= MIN_SELECTION:
            self.sel_text.value = f"已框选 {int(round(self.sel[2]))} × {int(round(self.sel[3]))} px"
        else:
            self.sel_text.value = "还没有框选区域（在图上按住拖动）"
        self._safe_update(self.sel_text)

    # ---------------------------------------------------------------- 拖框
    def _point(self, event):
        pos = getattr(event, "local_position", None)
        if pos is None:
            return 0.0, 0.0
        return float(getattr(pos, "x", 0.0)), float(getattr(pos, "y", 0.0))

    def _clamp_to_image(self, x: float, y: float):
        ix = min(max(0.0, x - self.off_x), self.img_w * self.scale)
        iy = min(max(0.0, y - self.off_y), self.img_h * self.scale)
        return ix / self.scale, iy / self.scale

    def _on_pan_start(self, event) -> None:
        if not self.img_w or not self.uri:
            return
        x, y = self._point(event)
        self._start_img = self._clamp_to_image(x, y)
        self.sel = [self._start_img[0], self._start_img[1], 0.0, 0.0]
        self._dragging = True
        self._render()

    def _on_pan_update(self, event) -> None:
        if not self._dragging or not self.img_w:
            return
        x, y = self._point(event)
        ix, iy = self._clamp_to_image(x, y)
        x0, y0 = self._start_img
        self.sel = [min(x0, ix), min(y0, iy), abs(ix - x0), abs(iy - y0)]
        self._render()
        self._update_sel_text()

    def _on_pan_end(self, _event) -> None:
        self._dragging = False
        if self.sel and (self.sel[2] < MIN_SELECTION or self.sel[3] < MIN_SELECTION):
            self.sel = None
        self._render()
        self._update_sel_text()

    def _clear_selection(self, _event=None) -> None:
        self.sel = None
        self._render()
        self._update_sel_text()

    # ---------------------------------------------------------------- 抠图
    async def _on_cutout(self, _event=None) -> None:
        source = self.source
        if source is None or not self.img_w:
            self.ctx.toast("先选一张图片")
            return
        folder = self.ctx.export_dir(source) if self.ctx.is_android else source.parent
        out_path = imagefile.unique_path(Path(folder), ai.cutout_result_name(source.name))

        state = {"text": "正在抠图…"}
        if not ai.model_ready():
            state["text"] = "正在下载抠图模型（首次约 168MB）…"

        def progress(done: int, total: int) -> None:
            state["text"] = f"正在下载抠图模型 {int(done * 100 / max(1, total))}%…"

        self.cutout_btn.disabled = True
        self.cutout_status.value = state["text"]
        self.cutout_status.color = theme.MUTED
        self._safe_update(self.cutout_btn)
        self._safe_update(self.cutout_status)

        task = asyncio.create_task(asyncio.to_thread(ai.cutout_copy, source, out_path, progress))
        try:
            while not task.done():
                if state["text"] != self.cutout_status.value:
                    self.cutout_status.value = state["text"]
                    self._safe_update(self.cutout_status)
                await asyncio.sleep(0.35)
            await task
        except Exception as exc:
            self.cutout_status.value = f"抠图失败：{exc}".split("\n")[0]
            self.cutout_status.color = theme.WARN
            self.cutout_btn.disabled = False
            self._safe_update(self.cutout_btn)
            self._safe_update(self.cutout_status)
            return

        self.cutout_btn.disabled = False
        self._safe_update(self.cutout_btn)
        self.cutout_status.value = f"已另存 {out_path.name}（透明背景 PNG，可去「图片创作」换底色）"
        self.cutout_status.color = theme.MUTED
        self._safe_update(self.cutout_status)
        if self.ctx.is_android:
            self.session.add_exports([out_path])
            self.session.notify()
        self.ctx.toast(f"抠图完成：{out_path.name}")

    # ---------------------------------------------------------------- 消除
    async def _on_erase(self, _event=None) -> None:
        source = self.source
        if source is None or not self.img_w:
            self.ctx.toast("先选一张图片")
            return
        if not self.sel or self.sel[2] < MIN_SELECTION or self.sel[3] < MIN_SELECTION:
            self.ctx.toast("先在预览图上按住拖一个框，框住要消除的东西")
            return
        box = tuple(int(round(value)) for value in self.sel)
        folder = self.ctx.export_dir(source) if self.ctx.is_android else source.parent
        out_path = imagefile.unique_path(Path(folder), ai.erase_result_name(source.name))

        self.erase_btn.disabled = True
        self.erase_status.value = "正在修补选区…"
        self.erase_status.color = theme.MUTED
        self._safe_update(self.erase_btn)
        self._safe_update(self.erase_status)
        try:
            await asyncio.to_thread(ai.erase_copy, source, box, out_path)
        except Exception as exc:
            self.erase_status.value = f"消除失败：{exc}".split("\n")[0]
            self.erase_status.color = theme.WARN
            self.erase_btn.disabled = False
            self._safe_update(self.erase_btn)
            self._safe_update(self.erase_status)
            return

        self.erase_btn.disabled = False
        self._safe_update(self.erase_btn)
        self.erase_status.value = f"已另存 {out_path.name}（选区已消除，预览已换成结果）"
        self.erase_status.color = theme.MUTED
        self._safe_update(self.erase_status)
        self._show_result(out_path)
        self._update_sel_text()
        if self.ctx.is_android:
            self.session.add_exports([out_path])
            self.session.notify()
        self.ctx.toast(f"消除完成：{out_path.name}")

    # ---------------------------------------------------------------- 工具
    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

    def on_show(self) -> None:
        self._ensure_caps()
        self.refresh()

    def on_resize(self) -> None:
        if self.enabled:
            self._render()
"""调色页：光效 / 色彩 / 细节 共 15 项参数 + 一键预设，松手即看效果，另存副本。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import adjust, imagefile, preview
from ..widgets import ImageStrip, empty_state, status_line
from .base import Feature


class AdjustFeature(Feature):
    id = "adjust"
    title = "调色"
    icon = ft.Icons.TUNE
    hint = "15 项调色 / 预设 / 颗粒暗角"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = AdjustPage(ctx)
        return self.view.control


class AdjustPage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session

        self.source: Optional[Path] = None
        self.params: dict[str, float] = dict(adjust.DEFAULTS)
        self.preset = "original"
        self.uri = ""
        self.img_w = 0
        self.img_h = 0
        self.stage_w = 320
        self.stage_h = 220
        self._render_seq = 0

        self.strip = ImageStrip(ctx, multiple=True, hint="调色只处理当前这一张")

        # ---- 预览 ----
        self.image = ft.Image(src="", fit=ft.BoxFit.CONTAIN, visible=False)
        self.empty_box = empty_state(ft.Icons.TUNE, "还没有可调色的图片", "在上面选择一张照片")
        self.stage = ft.Container(
            content=self.empty_box,
            bgcolor=theme.STAGE,
            border_radius=theme.RADIUS_CARD,
            width=self.stage_w,
            height=self.stage_h,
            alignment=ft.Alignment.CENTER,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )

        # ---- 预设 ----
        self.preset_chips: dict[str, ft.Container] = {}
        preset_row = []
        for key, (label, _params) in adjust.PRESETS.items():
            width = 50 if len(label) <= 2 else 62
            chip = theme.chip(label, key == self.preset,
                              on_click=lambda e, k=key: self._apply_preset(k), width=width, pad=8)
            self.preset_chips[key] = chip
            preset_row.append(chip)

        # ---- 滑块（按 光效 / 色彩 / 细节 分组，新参数加在 core/adjust.py 里会自动出现） ----
        self.sliders: dict[str, ft.Slider] = {}
        self.value_texts: dict[str, ft.Text] = {}
        slider_rows: dict[str, ft.Row] = {}
        for key, name, low, high, divisions, fmt in adjust.SLIDERS:
            value = self.params[key]
            text = ft.Text(fmt.format(value), size=12.5, color=theme.INK,
                           text_align=ft.TextAlign.RIGHT)
            slider = ft.Slider(
                value=value, min=low, max=high, divisions=divisions,
                active_color=theme.ACCENT, inactive_color=theme.LINE,
                thumb_color=theme.ACCENT, expand=True, data=key,
                on_change=self._on_slider_change, on_change_end=self._on_slider_end,
            )
            self.sliders[key] = slider
            self.value_texts[key] = text
            slider_rows[key] = ft.Row(
                [ft.Container(width=66, content=theme.body(name, size=12.5)),
                 slider,
                 ft.Container(width=46, alignment=ft.Alignment.CENTER_RIGHT, content=text)],
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )

        slider_panels = []
        for _group_id, group_name, keys in adjust.GROUPS:
            rows = [slider_rows[key] for key in keys if key in slider_rows]
            if rows:
                slider_panels.append(theme.panel(ft.Column(
                    [theme.label(group_name), theme.hairline(), *rows],
                    spacing=8, tight=True)))

        self.info_text = theme.body("—", size=13)
        self.reset_btn = theme.quiet_button("全部归零", icon=ft.Icons.RESTART_ALT,
                                            on_click=lambda e: self._apply_preset("original"))
        self.save_btn = theme.primary("另存调色副本", icon=ft.Icons.SAVE_ALT, on_click=self._on_save)
        self.status = status_line()

        self.control = ft.Column(
            [
                self.strip.control,
                theme.panel(ft.Column([self.stage], spacing=0, tight=True), padding=10, spacing=0),
                ft.Row(preset_row, spacing=8, run_spacing=8, wrap=True),
                *slider_panels,
                ft.Row([self.info_text, ft.Container(expand=True), self.reset_btn],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([self.save_btn]),
                self.status,
                theme.note("预览是缩小后的效果图；导出为 JPEG 副本，原图保持不变。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.session.subscribe(self.refresh)
        self.refresh()

    # ---------------------------------------------------------------- 数据刷新
    def refresh(self) -> None:
        current = self.session.current
        if current != self.source:
            self.source = current
            self.uri = ""
            self._set_params(dict(adjust.DEFAULTS), "original")
        if self.source is None:
            self.img_w = self.img_h = 0
            self.image.visible = False
            self.stage.content = self.empty_box
            self.info_text.value = "还没有选图片"
            self._layout_stage()
            self._safe_update(self.stage)
            self._safe_update(self.info_text)
            return
        try:
            self.img_w, self.img_h = preview.display_size(self.source)
        except Exception:
            self.img_w = self.img_h = 0
            self.image.visible = False
            self.stage.content = empty_state(ft.Icons.BROKEN_IMAGE, "这张图片打不开", "换一张试试")
            self._layout_stage()
            self._safe_update(self.stage)
            return
        self.image.visible = True
        self.stage.content = self.image
        self._update_info_text()
        self._layout_stage()
        if not self.uri:
            self._render_preview()
        else:
            self.image.src = self.uri
            self._safe_update(self.stage)

    def _update_info_text(self) -> None:
        if not self.img_w:
            self.info_text.value = "还没有选图片"
        else:
            self.info_text.value = f"输出 {self.img_w} × {self.img_h} px（原尺寸，不缩放）"
        self._safe_update(self.info_text)

    # ---------------------------------------------------------------- 参数
    def _set_params(self, params: dict, preset: Optional[str]) -> None:
        self.params = adjust.normalize_params(params)
        self.preset = preset or "custom"
        for key, _name, low, high, _div, fmt in adjust.SLIDERS:
            value = max(low, min(high, self.params[key]))
            slider = self.sliders.get(key)
            if slider is not None:
                slider.value = value
                self._safe_update(slider)
            text = self.value_texts.get(key)
            if text is not None:
                text.value = fmt.format(value)
                self._safe_update(text)
        self._paint_presets()

    def _paint_presets(self) -> None:
        for key, chip in self.preset_chips.items():
            selected = key == self.preset
            chip.bgcolor = theme.ACCENT_SOFT if selected else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if selected else theme.LINE)
            chip.content.color = theme.ACCENT if selected else theme.INK_SOFT
            chip.content.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_400
            self._safe_update(chip)

    def _apply_preset(self, key: str) -> None:
        label, params = adjust.PRESETS[key]
        self._set_params(params, key)
        if self.source is not None and self.img_w:
            self._render_preview()

    def _on_slider_change(self, event) -> None:
        key = event.control.data
        try:
            value = float(event.control.value)
        except (TypeError, ValueError):
            return
        self.params[key] = value
        for name, _label, _low, _high, _div, fmt in adjust.SLIDERS:
            if name == key:
                text = self.value_texts.get(key)
                if text is not None:
                    text.value = fmt.format(value)
                    self._safe_update(text)
                break

    def _on_slider_end(self, event) -> None:
        self._on_slider_change(event)
        if self.preset != "custom":
            self.preset = "custom"
            self._paint_presets()
        if self.source is not None and self.img_w:
            self._render_preview()

    # ---------------------------------------------------------------- 预览
    def _layout_stage(self) -> None:
        avail = max(240, self.ctx.content_width - 44)
        width = min(avail, 460)
        if not self.img_w or not self.img_h:
            self.stage_w, self.stage_h = width, 180
        else:
            ratio = self.img_w / self.img_h
            if ratio >= 1:
                height = int(width / ratio)
            else:
                height = int(min(width / ratio, width * 1.15))
            self.stage_w, self.stage_h = width, max(160, min(340, height))
        self.stage.width = self.stage_w
        self.stage.height = self.stage_h

    def _render_preview(self) -> None:
        if self.source is None or not self.img_w:
            return
        self._render_seq += 1
        seq = self._render_seq
        source = self.source
        params = dict(self.params)

        async def job():
            try:
                uri = await asyncio.to_thread(adjust.preview_uri, source, params)
            except Exception as exc:
                if seq == self._render_seq:
                    self.status.value = f"预览失败：{exc}"
                    self.status.color = theme.WARN
                    self._safe_update(self.status)
                return
            if seq != self._render_seq or source != self.source:
                return
            self.uri = uri
            self.image.src = uri
            self.image.visible = True
            self.stage.content = self.image
            self._layout_stage()
            self._safe_update(self.stage)

        try:
            asyncio.create_task(job())
        except RuntimeError:
            pass

    # ---------------------------------------------------------------- 导出
    async def _on_save(self, _event=None) -> None:
        if self.source is None or not self.img_w:
            self.ctx.toast("先选一张图片")
            return
        source = self.source
        params = dict(self.params)
        folder = self.ctx.export_dir(source) if self.ctx.is_android else source.parent
        out_path = imagefile.unique_path(Path(folder), adjust.result_name(source.name))

        self.save_btn.disabled = True
        self.status.value = "正在导出调色副本…"
        self.status.color = theme.MUTED
        self._safe_update(self.save_btn)
        self._safe_update(self.status)
        try:
            await asyncio.to_thread(adjust.apply_copy, source, params, out_path)
        except Exception as exc:
            self.status.value = f"导出失败：{exc}"
            self.status.color = theme.WARN
            self.save_btn.disabled = False
            self._safe_update(self.save_btn)
            self._safe_update(self.status)
            return

        self.save_btn.disabled = False
        self._safe_update(self.save_btn)
        self.status.value = f"已另存 {out_path.name}（{self.img_w} × {self.img_h}）"
        self.status.color = theme.MUTED
        self._safe_update(self.status)
        if self.ctx.is_android:
            self.session.add_exports([out_path])
            self.session.notify()
        self.ctx.toast(f"调色完成：{out_path.name}")

    # ---------------------------------------------------------------- 工具
    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

    def on_show(self) -> None:
        self.refresh()

    def on_resize(self) -> None:
        self.refresh()
        if self.img_w:
            self._layout_stage()
            self._safe_update(self.stage)

"""格式转换页：JPEG / PNG / WEBP / TIFF / BMP / ICO，默认 100% 无损，可一次转换多张。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import convert, imagefile, preview
from ..widgets import ImageStrip, status_line
from .base import Feature


class ConvertFeature(Feature):
    id = "convert"
    title = "格式转换"
    icon = ft.Icons.SWAP_HORIZ
    hint = "PNG / JPEG / TIFF / ICO 无损互转"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = ConvertPage(ctx)
        return self.view.control


class ConvertPage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session
        self.target = "PNG"

        self.strip = ImageStrip(ctx, multiple=True, hint="可多选，一次全部转换")

        self.chips: dict[str, ft.Container] = {}
        chip_row = []
        chip_widths = {"JPEG": 48, "PNG": 44, "WEBP": 52, "TIFF": 48, "BMP": 44, "ICO": 44}
        for key in convert.TARGET_ORDER:
            info = convert.TARGETS[key]
            chip = theme.chip(info["label"], key == self.target,
                              on_click=lambda e, k=key: self._set_target(k),
                              width=chip_widths.get(key, 60), pad=6)
            self.chips[key] = chip
            chip_row.append(chip)

        self.summary = theme.body("—", size=13)
        self.target_note = theme.note("")
        self.convert_btn = theme.primary("转换并另存", icon=ft.Icons.TRANSFORM, on_click=self._on_convert)
        self.status = status_line()

        self.control = ft.Column(
            [
                self.strip.control,
                theme.panel(ft.Column(
                    [theme.label("转换成"),
                     ft.Row(chip_row, spacing=6, run_spacing=8, wrap=True),
                     self.target_note, theme.hairline(), self.summary],
                    spacing=10, tight=True)),
                ft.Row([self.convert_btn]),
                self.status,
                theme.note("不缩放、不裁剪，默认 100% 无损；另存为新文件，原图保持不变。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.session.subscribe(self.refresh)
        self._paint_chips()
        self._sync_note()
        self.refresh()

    # ---------------------------------------------------------------- 选择
    def _set_target(self, key: str) -> None:
        self.target = key
        self._paint_chips()
        self._sync_note()
        self._update_summary()

    def _paint_chips(self) -> None:
        for key, chip in self.chips.items():
            selected = key == self.target
            chip.bgcolor = theme.ACCENT_SOFT if selected else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if selected else theme.LINE)
            chip.content.color = theme.ACCENT if selected else theme.INK_SOFT
            chip.content.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_400
            self._safe_update(chip)

    def _sync_note(self) -> None:
        info = convert.TARGETS[self.target]
        tag = "无损" if info["lossless"] else "最高质量"
        self.target_note.value = f"{info['label']}（{tag}）：{info['note']}"
        self._safe_update(self.target_note)

    def _update_summary(self) -> None:
        files = self.session.files
        if not files:
            self.summary.value = "还没有选图片"
            self._safe_update(self.summary)
            return
        current = self.session.current
        assert current is not None
        info = self.session.info(current)
        bits = [f"当前：{info.format or '?'}" if info else "当前：?"]
        if info and info.width:
            bits.append(f"{info.width} × {info.height} px")
        target_info = convert.TARGETS[self.target]
        bits.append(f"→ {target_info['label']}（{target_info['ext']}）")
        if len(files) > 1:
            bits.append(f"共 {len(files)} 张")
        self.summary.value = " · ".join(bits)
        self._safe_update(self.summary)

    def refresh(self) -> None:
        self._update_summary()

    # ---------------------------------------------------------------- 转换
    async def _on_convert(self, _event=None) -> None:
        files = list(self.session.files)
        if not files:
            self.ctx.toast("先选择图片")
            return
        target = self.target
        self.convert_btn.disabled = True
        self.status.value = f"正在转换 {len(files)} 张…"
        self.status.color = theme.MUTED
        self._safe_update(self.convert_btn)
        self._safe_update(self.status)

        def work():
            ok: list[tuple[Path, int]] = []
            failed: list[str] = []
            for path in files:
                try:
                    folder = self.ctx.export_dir(path) if self.ctx.is_android else path.parent
                    out_path = imagefile.unique_path(Path(folder), convert.result_name(path.name, target))
                    out, size = convert.convert_copy(path, target, out_path)
                    ok.append((out, size))
                except Exception as exc:
                    failed.append(f"{path.name}：{exc}")
            return ok, failed

        try:
            ok, failed = await asyncio.to_thread(work)
        except Exception as exc:
            self.status.value = f"转换出错：{exc}"
            self.status.color = theme.WARN
            self.convert_btn.disabled = False
            self._safe_update(self.convert_btn)
            self._safe_update(self.status)
            return

        self.convert_btn.disabled = False
        self._safe_update(self.convert_btn)
        if ok:
            names = [f"{out.name}（{convert.human_size(size)}）" for out, size in ok]
            detail = "、".join(names) if len(names) <= 2 else f"{names[0]} 等 {len(names)} 张"
            self.status.value = f"已转换 {len(ok)}/{len(files)} 张：{detail}"
            if self.ctx.is_android:
                self.session.add_exports([out for out, _ in ok])
                self.session.notify()
            self.ctx.toast(f"转换完成：{detail}")
        if failed:
            self.status.value = (self.status.value + "；失败：" + failed[0]) if ok else f"转换失败：{failed[0]}"
        self.status.color = theme.WARN if failed else theme.MUTED
        self._safe_update(self.status)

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
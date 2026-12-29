"""图片创作页：生成证件照（标准尺寸 + 底色）和图标（PNG + 多尺寸 ICO）。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import ai, create, imagefile
from ..widgets import ImageStrip, status_line
from .base import Feature

MODES = (("idphoto", "证件照", 68), ("icon", "图标", 54))


class CreateFeature(Feature):
    id = "create"
    title = "图片创作"
    icon = ft.Icons.AUTO_AWESOME
    hint = "证件照 / 图标"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = CreatePage(ctx)
        return self.view.control


class CreatePage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session
        # 同 AI 页：能力检测（会导入 rembg/onnxruntime，打包后的 exe 首次要几十秒）推迟到
        # 第一次点开本页时再做；电脑版先按可用显示"自动去背景"开关，安卓版直接不显示。
        self.caps: dict = {}
        self._caps_checked = False

        self.mode = "idphoto"
        self.spec = "1inch"
        self.bg = "blue"

        self.strip = ImageStrip(ctx, multiple=True, hint="只处理当前这一张")

        # ---- 模式 ----
        self.mode_chips: dict[str, ft.Container] = {}
        mode_row = []
        for key, label, width in MODES:
            chip = theme.chip(label, key == self.mode,
                              on_click=lambda e, k=key: self._set_mode(k), width=width, pad=8)
            self.mode_chips[key] = chip
            mode_row.append(chip)

        # ---- 证件照 ----
        self.spec_chips: dict[str, ft.Container] = {}
        spec_row = []
        for key in create.ID_ORDER:
            label = create.ID_SPECS[key]["label"]
            width = 58 if len(label) == 3 else 48
            chip = theme.chip(label, key == self.spec,
                              on_click=lambda e, k=key: self._set_spec(k), width=width, pad=6)
            self.spec_chips[key] = chip
            spec_row.append(chip)
        self.spec_note = theme.note("")

        self.bg_chips: dict[str, ft.Container] = {}
        bg_row = []
        for key in create.BG_ORDER:
            label = create.BG_COLORS[key][0]
            chip = theme.chip(label, key == self.bg,
                              on_click=lambda e, k=key: self._set_bg(k), width=52, pad=8)
            self.bg_chips[key] = chip
            bg_row.append(chip)
        self.bg_note = theme.note("")

        self.cutout_switch = ft.Switch(value=False, active_color=theme.ACCENT,
                                       on_change=self._on_cutout_change)
        self.cutout_row = ft.Row(
            [ft.Container(expand=True, content=theme.body(
                "自动去背景，换成上面选的底色（AI 抠图）", size=13)),
             self.cutout_switch],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self.cutout_row.visible = not ctx.is_android

        self.id_panel = theme.panel(ft.Column(
            [
                theme.label("规格"),
                ft.Row(spec_row, spacing=6, run_spacing=8, wrap=True),
                self.spec_note,
                theme.hairline(),
                theme.label("底色"),
                ft.Row(bg_row, spacing=8, run_spacing=8, wrap=True),
                self.bg_note,
                self.cutout_row,
            ],
            spacing=10, tight=True))

        # ---- 图标 ----
        self.icon_panel = theme.panel(ft.Column(
            [
                theme.label("图标"),
                theme.body("居中裁成正方形，一次生成两个文件：", size=13),
                theme.body("· 512 × 512 的 PNG（保留透明）", size=13),
                theme.body("· 内含 16 / 32 / 48 / 64 / 128 / 256 六档的 ICO", size=13),
            ],
            spacing=8, tight=True))
        self.icon_panel.content.horizontal_alignment = ft.CrossAxisAlignment.STRETCH

        self.run_btn = theme.primary("生成证件照", icon=ft.Icons.FACE, on_click=self._on_run)
        self.status = status_line()

        self.control = ft.Column(
            [
                self.strip.control,
                ft.Row(mode_row, spacing=8),
                self.id_panel,
                self.icon_panel,
                ft.Row([self.run_btn]),
                self.status,
                theme.note("生成的是新文件，保存在原图旁边（手机版点底部「保存到相册」）；原图保持不变。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.session.subscribe(self.refresh)
        self._sync_notes()
        self._sync_mode()

    # ---------------------------------------------------------------- 选择
    def _paint(self, chips: dict[str, ft.Container], key: str) -> None:
        for name, chip in chips.items():
            selected = name == key
            chip.bgcolor = theme.ACCENT_SOFT if selected else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if selected else theme.LINE)
            chip.content.color = theme.ACCENT if selected else theme.INK_SOFT
            chip.content.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_400
            self._safe_update(chip)

    def _set_mode(self, key: str) -> None:
        self.mode = key
        self._paint(self.mode_chips, key)
        self._sync_mode()

    def _set_spec(self, key: str) -> None:
        self.spec = key
        self._paint(self.spec_chips, key)
        self._sync_notes()

    def _set_bg(self, key: str) -> None:
        self.bg = key
        self._paint(self.bg_chips, key)
        self._sync_notes()

    def _on_cutout_change(self, event) -> None:
        if event.control.value:
            self.status.value = "已开启自动去背景：首次会下载约 168MB 抠图模型，之后每张约 1~3 秒。"
            self.status.color = theme.MUTED
            self._safe_update(self.status)
        self._sync_notes()

    def _sync_mode(self) -> None:
        is_id = self.mode == "idphoto"
        self.id_panel.visible = is_id
        self.icon_panel.visible = not is_id
        if is_id:
            self.run_btn.content = "生成证件照"
            self.run_btn.icon = ft.Icons.FACE
        else:
            self.run_btn.content = "生成图标（PNG + ICO）"
            self.run_btn.icon = ft.Icons.WALLPAPER
        self._safe_update(self.id_panel)
        self._safe_update(self.icon_panel)
        self._safe_update(self.run_btn)

    def _sync_notes(self) -> None:
        spec = create.ID_SPECS[self.spec]
        width, height = spec["px"]
        self.spec_note.value = f"{spec['label']}：{spec['mm']}，成品 {width} × {height} px（300 dpi）"
        self._safe_update(self.spec_note)
        if self.cutout_switch.value and self.cutout_row.visible:
            self.bg_note.value = "会先用 AI 把主体抠出来，再铺上所选底色并按证件照构图。"
        elif self.session.current is not None and self._current_has_alpha():
            self.bg_note.value = "当前图片带透明背景，会直接铺上所选底色。"
        else:
            self.bg_note.value = "底色只在图片透明或开启自动去背景时生效；普通照片只按规格裁切。"
        self._safe_update(self.bg_note)

    def _current_has_alpha(self) -> bool:
        try:
            from PIL import Image
            current = self.session.current
            if current is None:
                return False
            with Image.open(current) as img:
                return create.has_alpha(img)
        except Exception:
            return False

    def refresh(self) -> None:
        self._sync_notes()

    # ---------------------------------------------------------------- 生成
    async def _on_run(self, _event=None) -> None:
        source = self.session.current
        if source is None:
            self.ctx.toast("先选一张图片")
            return

        mode = self.mode
        spec, bg = self.spec, self.bg
        use_cutout = bool(self.cutout_switch.value and self.cutout_row.visible)
        state = {"text": "正在生成…"}

        def progress(done: int, total: int) -> None:
            pct = int(done * 100 / max(1, total))
            state["text"] = f"正在下载抠图模型 {pct}%（首次约 168MB）…"

        def work():
            folder = self.ctx.export_dir(source) if self.ctx.is_android else source.parent
            if mode == "idphoto":
                out_path = imagefile.unique_path(
                    Path(folder), create.id_photo_name(source.name, spec, bg))
                kwargs = {}
                if use_cutout:
                    kwargs["cutout"] = lambda img: ai.cutout_image(img, progress=progress)
                out, width, height = create.make_id_photo(source, spec, bg, out_path, **kwargs)
                return ("idphoto", out, width, height)
            png_path, ico_path = create.make_icon(source, Path(folder))
            return ("icon", png_path, ico_path)

        self.run_btn.disabled = True
        self.status.value = "正在准备抠图模型…" if use_cutout else "正在生成…"
        self.status.color = theme.MUTED
        self._safe_update(self.run_btn)
        self._safe_update(self.status)

        task = asyncio.create_task(asyncio.to_thread(work))
        try:
            while not task.done():
                if state["text"] != self.status.value:
                    self.status.value = state["text"]
                    self._safe_update(self.status)
                await asyncio.sleep(0.35)
            result = await task
        except Exception as exc:
            self.status.value = f"生成失败：{exc}".split("\n")[0]
            self.status.color = theme.WARN
            self.run_btn.disabled = False
            self._safe_update(self.run_btn)
            self._safe_update(self.status)
            return

        self.run_btn.disabled = False
        self._safe_update(self.run_btn)
        if result[0] == "idphoto":
            _, out, width, height = result
            self.status.value = f"已生成 {out.name}（{width} × {height} px · 300 dpi）"
            self.ctx.toast(f"证件照已生成：{out.name}")
            exports = [out]
        else:
            _, png_path, ico_path = result
            self.status.value = f"已生成 {png_path.name}（512）和 {ico_path.name}（多尺寸）"
            self.ctx.toast(f"图标已生成：{ico_path.name}")
            exports = [png_path, ico_path]
        self.status.color = theme.MUTED
        self._safe_update(self.status)
        if self.ctx.is_android:
            self.session.add_exports(exports)
            self.session.notify()

    # ---------------------------------------------------------------- 工具
    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

    def _ensure_caps(self) -> None:
        if self._caps_checked:
            return
        self._caps_checked = True
        self.caps = ai.capabilities() or {}
        self.cutout_row.visible = bool(self.caps.get("cutout")) and not self.ctx.is_android
        self._safe_update(self.cutout_row)

    def on_show(self) -> None:
        self._ensure_caps()
        self.refresh()

    def on_resize(self) -> None:
        self.refresh()
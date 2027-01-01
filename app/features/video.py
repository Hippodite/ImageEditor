"""视频功能页：视频字幕去除、视频截取图片帧、截取 GIF 动图。

桌面版用本机 OpenCV 读帧 + 随包内置的 ffmpeg 擦字幕，全部离线完成。
手机版 APK 里没有这些原生依赖，点开这一页会显示"仅电脑版提供"的说明，不会报错。
能力检测和 AI 修图页一样延迟到第一次点开这一页时再做（避免拖慢启动）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import imagefile, video
from ..widgets import empty_state, status_line
from .base import Feature

MIN_ROI = 4.0          # 源视频像素小于 4px 的框当误触
GIF_WIDTHS = (360, 480, 640)
GIF_FPS = (8, 12, 15)


def _fmt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds or 0.0))
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return f"{minutes:02d}:{rest:04.1f}"


class VideoFeature(Feature):
    id = "video"
    title = "视频"
    icon = ft.Icons.VIDEO_LIBRARY
    hint = "去字幕 / 截帧 / 截 GIF"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = VideoPage(ctx)
        return self.view.control


class VideoPage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.caps: dict = {}
        self.enabled = False
        self._caps_checked = False

        self.video: Optional[Path] = None
        self.info: dict = {}
        self.t = 0.0
        self.uri = ""
        self.img_w = 0
        self.img_h = 0
        self.scale = 1.0
        self.off_x = 0.0
        self.off_y = 0.0
        self.stage_w = 320
        self.stage_h = 200
        self._preview_seq = 0

        self.roi: Optional[list[float]] = None      # 归一化 [x, y, w, h]（0~1，相对源画面）
        self._drag_origin = (0.0, 0.0)
        self._dragging = False

        self.gif_width = 480
        self.gif_fps = 12
        self.gif_start = 0.0
        self.gif_end = 0.0
        self.sub_mode = "delogo"
        self._busy = False

        # ---- 不支持时的说明（手机版） ----
        self.unsupported = theme.panel(ft.Column(
            [
                ft.Icon(ft.Icons.VIDEO_LIBRARY, size=36, color=theme.ACCENT_LINE),
                theme.body("视频去字幕 / 截取图片 / 截取动图只在电脑版提供", size=14),
                theme.note("手机版安装包没有内置视频解码器和 ffmpeg；"
                           "可以在手机上继续用位置、裁剪、调色、格式转换、图片创作等功能，"
                           "把视频传到电脑上用电脑版处理字幕和动图。"),
            ],
            spacing=8, tight=True))

        # ---- 选择视频 ----
        self.pick_btn = theme.secondary("选择视频", icon=ft.Icons.VIDEO_LIBRARY,
                                        on_click=self._on_pick)
        self.name_text = ft.Text("还没有选视频", size=14, weight=ft.FontWeight.W_500,
                                 color=theme.INK, max_lines=1,
                                 overflow=ft.TextOverflow.ELLIPSIS)
        self.meta_text = theme.note("支持 mp4 / mov / mkv / avi / webm 等常见格式；原视频不会被改动")
        self.pick_panel = theme.panel(ft.Column(
            [theme.label("选择视频"), ft.Row([self.pick_btn]), self.name_text, self.meta_text],
            spacing=8, tight=True))

        # ---- 预览舞台（可拖框选字幕区域） ----
        self.image_layer = ft.Image(src="", left=0, top=0, width=1, height=1,
                                    visible=False, fit=ft.BoxFit.FILL)
        self.roi_box = ft.Container(visible=False, bgcolor="#33FFFFFF",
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

        self.time_text = ft.Text("00:00.0 / 00:00.0", size=12.5, color=theme.INK)
        self.time_slider = ft.Slider(
            value=0, min=0, max=1, divisions=1, expand=True,
            active_color=theme.ACCENT, inactive_color=theme.LINE,
            thumb_color=theme.ACCENT, disabled=True,
            on_change=self._on_time_change, on_change_end=self._on_time_end,
        )
        self.preview_panel = theme.panel(ft.Column(
            [
                theme.label("预览与定位"),
                self.stage_host,
                self.time_slider,
                ft.Row([self.time_text, ft.Container(expand=True),
                        theme.note("拖时间条选画面；去字幕时在预览上按住拖框")],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ],
            spacing=8, tight=True))

        # ---- 截取图片帧 ----
        self.frame_btn = theme.secondary("保存当前帧为 PNG", icon=ft.Icons.PHOTO_CAMERA,
                                         on_click=self._on_extract, expand=True)
        self.frame_status = status_line("把时间条拖到想要的画面，再点这里保存成 PNG 图片")
        self.frame_panel = theme.panel(ft.Column(
            [
                theme.label("截取图片"),
                theme.body("把视频当前画面另存为 PNG 图片，保存在视频所在文件夹。", size=13),
                ft.Row([self.frame_btn]),
                self.frame_status,
            ],
            spacing=10, tight=True))

        # ---- 截取 GIF 动图 ----
        self.range_text = ft.Text("起点 0.0s · 终点 0.0s · 时长 0.0s", size=12.5, color=theme.INK_SOFT)
        self.start_btn = theme.quiet_button("起点设为当前", icon=ft.Icons.FLAG,
                                            on_click=self._on_set_start)
        self.end_btn = theme.quiet_button("终点设为当前", icon=ft.Icons.OUTBOUND,
                                          on_click=self._on_set_end)
        self.width_chips: dict[int, ft.Container] = {}
        self.fps_chips: dict[int, ft.Container] = {}
        for width in GIF_WIDTHS:
            self.width_chips[width] = theme.chip(
                f"宽 {width}", width == self.gif_width,
                on_click=lambda e, v=width: self._set_gif_width(v), width=64, pad=8)
        for fps in GIF_FPS:
            self.fps_chips[fps] = theme.chip(
                f"{fps} fps", fps == self.gif_fps,
                on_click=lambda e, v=fps: self._set_gif_fps(v), width=54, pad=8)
        self.gif_btn = theme.primary("生成 GIF 动图", icon=ft.Icons.GIF_BOX,
                                     on_click=self._on_make_gif)
        self.gif_status = status_line("动图片段最长 15 秒；GIF 会直接生成在视频旁边")
        self.gif_panel = theme.panel(ft.Column(
            [
                theme.label("截取动图 GIF"),
                theme.body("先用预览定位，点「起点设为当前 / 终点设为当前」圈出片段，再生成循环 GIF。",
                           size=13),
                ft.Row([self.start_btn, self.end_btn], spacing=4),
                self.range_text,
                ft.Row([theme.note("宽度"), *self.width_chips.values()], spacing=4,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([theme.note("帧率"), *self.fps_chips.values(), ft.Container(expand=True)],
                       spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([self.gif_btn]),
                self.gif_status,
            ],
            spacing=10, tight=True))

        # ---- 视频去字幕 ----
        self.roi_text = theme.body("还没有框选字幕区域（在预览图上按住拖一个框，框住字幕所在区域）", size=13)
        self.clear_roi_btn = theme.quiet_button("清除框选", icon=ft.Icons.DESELECT,
                                                on_click=self._clear_roi)
        self.mode_chips: dict[str, ft.Container] = {}
        for mode_id, mode_name in video.SUBTITLE_MODES:
            self.mode_chips[mode_id] = theme.chip(
                mode_name, mode_id == self.sub_mode,
                on_click=lambda e, v=mode_id: self._set_sub_mode(v), width=82, pad=8)
        self.sub_btn = theme.primary("去除字幕并另存视频", icon=ft.Icons.SUBTITLES_OFF,
                                     on_click=self._on_remove_subtitle)
        self.sub_status = status_line("处理结果另存为 MP4（保留声音），原视频保持不变")
        self.sub_panel = theme.panel(ft.Column(
            [
                theme.label("视频字幕去除"),
                theme.body("在预览图上框住字幕所在区域（通常在画面底部），选一种处理方式再点去除。"
                           "适合位置固定的字幕、台标、贴片文字。", size=13),
                ft.Row([theme.note("方式"), *self.mode_chips.values()], spacing=4,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([self.roi_text, ft.Container(expand=True), self.clear_roi_btn],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([self.sub_btn]),
                self.sub_status,
                theme.note("「智能擦除」用周围画面插值补全选区；「模糊遮挡 / 马赛克」保留原画面并做遮挡，"
                           "字幕位置有轻微移动时更稳。处理耗时大约等于视频时长。"),
            ],
            spacing=10, tight=True))

        self.tools_panel = ft.Column(
            [self.pick_panel, self.preview_panel, self.frame_panel, self.gif_panel, self.sub_panel],
            spacing=theme.GAP, tight=True)

        self.control = ft.Column(
            [self.unsupported, self.tools_panel],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )
        self.unsupported.visible = False
        self._render_stage()

    # ---------------------------------------------------------------- 能力检测
    def _ensure_caps(self) -> None:
        if self._caps_checked:
            return
        self._caps_checked = True
        try:
            self.caps = video.capabilities() or {}
        except Exception:
            self.caps = {}
        self.enabled = bool(self.caps.get("probe") or self.caps.get("frame"))
        self.tools_panel.visible = self.enabled
        self.unsupported.visible = not self.enabled
        if self.enabled:
            if not self.caps.get("subtitle"):
                self.sub_btn.disabled = True
                self.sub_status.value = "当前环境没有可用的 ffmpeg，去字幕暂不可用；截帧和 GIF 仍可使用。"
                self.sub_status.color = theme.WARN
            if not self.caps.get("gif"):
                self.gif_btn.disabled = True
            self._render_stage()
        self._safe_update(self.tools_panel)
        self._safe_update(self.unsupported)
        self._safe_update(self.sub_btn)
        self._safe_update(self.sub_status)

    # ---------------------------------------------------------------- 选择视频
    async def _on_pick(self, _event=None) -> None:
        if self._busy:
            self.ctx.toast("正在处理上一个任务，请稍候")
            return
        path = await self.ctx.pick_video()
        if path is None:
            return
        if path.suffix.lower() not in video.VIDEO_SUFFIXES:
            self.ctx.toast("这个文件不是支持的视频格式", error=True)
            return
        self.meta_text.value = "正在读取视频信息…"
        self._safe_update(self.meta_text)
        try:
            info = await asyncio.to_thread(video.probe, path)
        except Exception as exc:
            self.meta_text.value = f"读取失败：{exc}".split("\n")[0]
            self.meta_text.color = theme.WARN
            self._safe_update(self.meta_text)
            self.ctx.toast(f"读取视频失败：{exc}", error=True)
            return
        self.video = path
        self.info = info
        duration = float(info.get("duration") or 0.0)
        self.img_w = int(info.get("width") or 0)
        self.img_h = int(info.get("height") or 0)
        self.t = 0.0
        self.uri = ""
        self.roi = None
        self.gif_start = 0.0
        self.gif_end = min(duration, 3.0) if duration > 0 else 0.0
        self._sync_video_texts()
        self._sync_slider(duration)
        self._update_range_text()
        self._update_roi_text()
        self.frame_status.value = "把时间条拖到想要的画面，再点这里保存成 PNG 图片"
        self.frame_status.color = theme.MUTED
        self.gif_status.value = "动图片段最长 15 秒；GIF 会直接生成在视频旁边"
        self.gif_status.color = theme.MUTED
        self.sub_status.value = "处理结果另存为 MP4（保留声音），原视频保持不变"
        self.sub_status.color = theme.MUTED
        self._safe_update(self.frame_status)
        self._safe_update(self.gif_status)
        self._safe_update(self.sub_status)
        await self._load_preview()

    def _sync_video_texts(self) -> None:
        if self.video is None:
            self.name_text.value = "还没有选视频"
            self.meta_text.value = "支持 mp4 / mov / mkv / avi / webm 等常见格式；原视频不会被改动"
            self.meta_text.color = theme.MUTED
        else:
            info = self.info
            bits = [_fmt_time(info.get("duration") or 0.0)]
            if info.get("width"):
                bits.append(f"{info['width']}×{info['height']}")
            if info.get("fps"):
                bits.append(f"{info['fps']:.0f} fps")
            bits.append("有音轨" if info.get("has_audio") else "无音轨")
            self.name_text.value = self.video.name
            self.meta_text.value = " · ".join(bits)
            self.meta_text.color = theme.MUTED
        self._safe_update(self.name_text)
        self._safe_update(self.meta_text)

    def _sync_slider(self, duration: float) -> None:
        if duration <= 0.05:
            self.time_slider.disabled = True
            self.time_slider.min = 0
            self.time_slider.max = 1
            self.time_slider.divisions = 1
            self.time_slider.value = 0
        else:
            self.time_slider.disabled = False
            self.time_slider.min = 0
            self.time_slider.max = duration
            self.time_slider.divisions = max(2, min(1200, int(round(duration * 5))))
            self.time_slider.value = 0
        self.time_text.value = f"{_fmt_time(self.t)} / {_fmt_time(duration)}"
        self._safe_update(self.time_slider)
        self._safe_update(self.time_text)

    # ---------------------------------------------------------------- 预览与拖框
    async def _load_preview(self) -> None:
        if self.video is None or not self.img_w or not self.img_h:
            self.uri = ""
            self._render_stage()
            return
        self._preview_seq += 1
        seq = self._preview_seq
        path = self.video
        t = self.t
        try:
            uri = await asyncio.to_thread(video.preview_uri, path, t)
        except Exception as exc:
            if seq == self._preview_seq:
                self.frame_status.value = f"预览失败：{exc}".split("\n")[0]
                self.frame_status.color = theme.WARN
                self._safe_update(self.frame_status)
            return
        if seq != self._preview_seq or path != self.video:
            return
        self.uri = uri
        self._render_stage()

    def _relayout(self) -> None:
        avail = max(220, self.ctx.content_width - 50)
        stage_w = min(avail, 430)
        if not self.img_w or not self.img_h:
            self.stage_w, self.stage_h = stage_w, 190
            self.scale = 1.0
            self.off_x = self.off_y = 0.0
            return
        ratio = self.img_w / self.img_h
        if ratio >= 1:
            stage_h = int(stage_w / ratio)
        else:
            stage_h = int(min(stage_w / ratio, stage_w * 1.2))
        stage_h = max(140, min(320, stage_h))
        self.stage_w, self.stage_h = stage_w, stage_h
        self.scale = min(stage_w / self.img_w, stage_h / self.img_h)
        self.off_x = (stage_w - self.img_w * self.scale) / 2
        self.off_y = (stage_h - self.img_h * self.scale) / 2

    def _render_stage(self) -> None:
        self._relayout()
        self.stage.width = self.stage_w
        self.stage.height = self.stage_h
        self.stage_host.width = self.stage_w
        self.stage_host.height = self.stage_h
        if not self.uri or not self.img_w:
            self.image_layer.visible = False
            self.roi_box.visible = False
            self.stage.controls = [ft.Container(
                width=self.stage_w, height=self.stage_h,
                alignment=ft.Alignment.CENTER,
                content=empty_state(ft.Icons.VIDEO_LIBRARY, "还没有选视频",
                                    "点上面的「选择视频」挑一个视频文件"),
            )]
            self._safe_update(self.stage)
            self._safe_update(self.stage_host)
            return
        self.image_layer.left = self.off_x
        self.image_layer.top = self.off_y
        self.image_layer.width = self.img_w * self.scale
        self.image_layer.height = self.img_h * self.scale
        self.image_layer.src = self.uri
        self.image_layer.visible = True
        if self.roi and self.roi[2] > 0 and self.roi[3] > 0:
            self.roi_box.left = self.off_x + self.roi[0] * self.img_w * self.scale
            self.roi_box.top = self.off_y + self.roi[1] * self.img_h * self.scale
            self.roi_box.width = max(1.0, self.roi[2] * self.img_w * self.scale)
            self.roi_box.height = max(1.0, self.roi[3] * self.img_h * self.scale)
            self.roi_box.visible = True
        else:
            self.roi_box.visible = False
        self.stage.controls = [self.image_layer, self.roi_box]
        self._safe_update(self.stage)
        self._safe_update(self.stage_host)

    def _on_time_change(self, event) -> None:
        try:
            self.t = float(event.control.value or 0.0)
        except (TypeError, ValueError):
            return
        duration = float(self.info.get("duration") or 0.0)
        self.time_text.value = f"{_fmt_time(self.t)} / {_fmt_time(duration)}"
        self._safe_update(self.time_text)

    def _on_time_end(self, event) -> None:
        self._on_time_change(event)
        if self.video is not None:
            try:
                asyncio.create_task(self._load_preview())
            except RuntimeError:
                pass

    def _point(self, event):
        pos = getattr(event, "local_position", None)
        if pos is None:
            return 0.0, 0.0
        return float(getattr(pos, "x", 0.0)), float(getattr(pos, "y", 0.0))

    def _to_norm(self, x: float, y: float):
        if not self.img_w or not self.img_h or self.scale <= 0:
            return 0.0, 0.0
        nx = (x - self.off_x) / (self.img_w * self.scale)
        ny = (y - self.off_y) / (self.img_h * self.scale)
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def _on_pan_start(self, event) -> None:
        if not self.uri or not self.img_w:
            return
        x, y = self._to_norm(*self._point(event))
        self._drag_origin = (x, y)
        self.roi = [x, y, 0.0, 0.0]
        self._dragging = True
        self._render_stage()

    def _on_pan_update(self, event) -> None:
        if not self._dragging or not self.img_w:
            return
        x, y = self._to_norm(*self._point(event))
        x0, y0 = self._drag_origin
        self.roi = [min(x0, x), min(y0, y), abs(x - x0), abs(y - y0)]
        self._render_stage()
        self._update_roi_text()

    def _on_pan_end(self, _event) -> None:
        self._dragging = False
        if self.roi:
            box = self._roi_box_px()
            if box[2] < MIN_ROI or box[3] < MIN_ROI:
                self.roi = None
        self._render_stage()
        self._update_roi_text()

    def _roi_box_px(self) -> tuple[int, int, int, int]:
        if not self.roi or not self.img_w or not self.img_h:
            return 0, 0, 0, 0
        x = int(round(self.roi[0] * self.img_w))
        y = int(round(self.roi[1] * self.img_h))
        w = int(round(self.roi[2] * self.img_w))
        h = int(round(self.roi[3] * self.img_h))
        x = max(0, min(x, self.img_w - 1))
        y = max(0, min(y, self.img_h - 1))
        w = max(0, min(w, self.img_w - x))
        h = max(0, min(h, self.img_h - y))
        return x, y, w, h

    def _update_roi_text(self) -> None:
        box = self._roi_box_px()
        if self.roi and box[2] >= MIN_ROI and box[3] >= MIN_ROI:
            self.roi_text.value = (f"已框选字幕区域：左上角 ({box[0]}, {box[1]})，大小 {box[2]} × {box[3]} px")
            self.roi_text.color = theme.INK_SOFT
        else:
            self.roi_text.value = "还没有框选字幕区域（在预览图上按住拖一个框，框住字幕所在区域）"
            self.roi_text.color = theme.INK_SOFT
        self._safe_update(self.roi_text)

    def _clear_roi(self, _event=None) -> None:
        self.roi = None
        self._render_stage()
        self._update_roi_text()

    # ---------------------------------------------------------------- 选项
    def _paint_chips(self, chips: dict, selected, compare=str) -> None:
        for key, chip in chips.items():
            active = compare(key) == compare(selected)
            chip.bgcolor = theme.ACCENT_SOFT if active else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if active else theme.LINE)
            chip.content.color = theme.ACCENT if active else theme.INK_SOFT
            chip.content.weight = ft.FontWeight.W_600 if active else ft.FontWeight.W_400
            self._safe_update(chip)

    def _set_gif_width(self, value: int) -> None:
        self.gif_width = int(value)
        self._paint_chips(self.width_chips, self.gif_width, str)

    def _set_gif_fps(self, value: int) -> None:
        self.gif_fps = int(value)
        self._paint_chips(self.fps_chips, self.gif_fps, str)

    def _set_sub_mode(self, mode: str) -> None:
        if mode not in ("delogo", "blur", "mosaic"):
            return
        self.sub_mode = mode
        self._paint_chips(self.mode_chips, self.sub_mode, str)

    def _update_range_text(self) -> None:
        self.range_text.value = (
            f"起点 {self.gif_start:.1f}s · 终点 {self.gif_end:.1f}s · "
            f"时长 {max(0.0, self.gif_end - self.gif_start):.1f}s"
        )
        self._safe_update(self.range_text)

    def _on_set_start(self, _event=None) -> None:
        if self.video is None:
            self.ctx.toast("先选一个视频")
            return
        duration = float(self.info.get("duration") or 0.0)
        start = max(0.0, min(self.t, max(0.0, duration - 0.1)))
        self.gif_start = start
        if self.gif_end <= self.gif_start + 0.05:
            self.gif_end = min(duration, self.gif_start + 3.0)
        if self.gif_end - self.gif_start > video.GIF_MAX_SECONDS:
            self.gif_end = self.gif_start + video.GIF_MAX_SECONDS
        self._update_range_text()

    def _on_set_end(self, _event=None) -> None:
        if self.video is None:
            self.ctx.toast("先选一个视频")
            return
        duration = float(self.info.get("duration") or 0.0)
        end = max(0.0, min(self.t, duration))
        if end <= self.gif_start + 0.05:
            self.ctx.toast("终点要晚于起点：先把时间条拖到起点之后再点「终点设为当前」")
            return
        if end - self.gif_start > video.GIF_MAX_SECONDS:
            self.gif_end = min(duration, self.gif_start + video.GIF_MAX_SECONDS)
            self.ctx.toast(f"动图片段最长 {video.GIF_MAX_SECONDS:.0f} 秒，终点已自动收在起点后 15 秒")
        else:
            self.gif_end = end
        self._update_range_text()

    # ---------------------------------------------------------------- 截取图片帧
    async def _on_extract(self, _event=None) -> None:
        if self.video is None:
            self.ctx.toast("先选一个视频")
            return
        if self._busy:
            self.ctx.toast("正在处理上一个任务，请稍候")
            return
        source = self.video
        t = self.t
        out_path = imagefile.unique_path(source.parent, video.frame_result_name(source.name, t))
        self._busy = True
        self.frame_btn.disabled = True
        self.frame_status.value = f"正在保存 {_fmt_time(t)} 的画面…"
        self.frame_status.color = theme.MUTED
        self._safe_update(self.frame_btn)
        self._safe_update(self.frame_status)
        try:
            await asyncio.to_thread(video.extract_frame, source, t, out_path)
        except Exception as exc:
            self._busy = False
            self.frame_btn.disabled = False
            self.frame_status.value = f"截取失败：{exc}".split("\n")[0]
            self.frame_status.color = theme.WARN
            self._safe_update(self.frame_btn)
            self._safe_update(self.frame_status)
            return
        self._busy = False
        self.frame_btn.disabled = False
        self.frame_status.value = f"已保存 {out_path.name}（{self.img_w} × {self.img_h} px）"
        self.frame_status.color = theme.MUTED
        self._safe_update(self.frame_btn)
        self._safe_update(self.frame_status)
        self.ctx.toast(f"已截取图片：{out_path.name}")

    # ---------------------------------------------------------------- 截取 GIF
    async def _on_make_gif(self, _event=None) -> None:
        if self.video is None:
            self.ctx.toast("先选一个视频")
            return
        if self._busy:
            self.ctx.toast("正在处理上一个任务，请稍候")
            return
        if not self.caps.get("gif", True):
            self.ctx.toast("当前环境不支持生成 GIF", error=True)
            return
        start, end = float(self.gif_start), float(self.gif_end)
        duration = float(self.info.get("duration") or 0.0)
        if end <= start + 0.05:
            self.ctx.toast("片段太短：请用「起点 / 终点设为当前」选一段再生成", error=True)
            return
        if end - start > video.GIF_MAX_SECONDS + 1e-6:
            self.ctx.toast(f"动图片段最长 {video.GIF_MAX_SECONDS:.0f} 秒，请缩短范围", error=True)
            return
        if duration > 0:
            end = min(end, duration)
        source = self.video
        width, fps = self.gif_width, self.gif_fps
        out_path = imagefile.unique_path(source.parent, video.gif_result_name(source.name, start, end))
        state = {"text": "正在生成 GIF… 0%"}

        def progress(fraction: float) -> None:
            try:
                pct = int(round(max(0.0, min(1.0, float(fraction))) * 100))
            except Exception:
                pct = 0
            state["text"] = f"正在生成 GIF… {pct}%"

        self._busy = True
        self.gif_btn.disabled = True
        self.gif_status.value = state["text"]
        self.gif_status.color = theme.MUTED
        self._safe_update(self.gif_btn)
        self._safe_update(self.gif_status)
        task = asyncio.create_task(asyncio.to_thread(
            video.make_gif, source, start, end, out_path, width, fps,
            video.GIF_MAX_SECONDS, progress))
        try:
            while not task.done():
                if state["text"] != self.gif_status.value:
                    self.gif_status.value = state["text"]
                    self._safe_update(self.gif_status)
                await asyncio.sleep(0.2)
            await task
        except Exception as exc:
            self._busy = False
            self.gif_btn.disabled = False
            self.gif_status.value = f"GIF 生成失败：{exc}".split("\n")[0]
            self.gif_status.color = theme.WARN
            self._safe_update(self.gif_btn)
            self._safe_update(self.gif_status)
            return
        self._busy = False
        self.gif_btn.disabled = False
        self.gif_status.value = (f"已生成 {out_path.name}（{end - start:.1f} 秒 · 宽 {width}px · "
                                 f"{fps} fps · 循环播放）")
        self.gif_status.color = theme.MUTED
        self._safe_update(self.gif_btn)
        self._safe_update(self.gif_status)
        self.ctx.toast(f"动图已生成：{out_path.name}")

    # ---------------------------------------------------------------- 去除视频字幕
    async def _on_remove_subtitle(self, _event=None) -> None:
        if self.video is None:
            self.ctx.toast("先选一个视频")
            return
        if self._busy:
            self.ctx.toast("正在处理上一个任务，请稍候")
            return
        if not self.caps.get("subtitle", True):
            self.ctx.toast("当前环境没有可用的 ffmpeg，无法去除字幕", error=True)
            return
        box = self._roi_box_px()
        if not self.roi or box[2] < MIN_ROI or box[3] < MIN_ROI:
            self.ctx.toast("先在预览图上按住拖一个框，框住字幕所在的区域")
            return
        source = self.video
        mode = self.sub_mode
        duration = float(self.info.get("duration") or 0.0)
        out_path = imagefile.unique_path(source.parent, video.subtitle_result_name(source.name))
        state = {"text": "正在处理视频… 0%"}

        def progress(fraction: float) -> None:
            try:
                pct = int(round(max(0.0, min(1.0, float(fraction))) * 100))
            except Exception:
                pct = 0
            state["text"] = f"正在处理视频… {pct}%"

        self._busy = True
        self.sub_btn.disabled = True
        self.sub_status.value = state["text"]
        self.sub_status.color = theme.MUTED
        self._safe_update(self.sub_btn)
        self._safe_update(self.sub_status)
        task = asyncio.create_task(asyncio.to_thread(
            video.remove_subtitle, source, out_path, box, mode, duration, progress))
        try:
            while not task.done():
                if state["text"] != self.sub_status.value:
                    self.sub_status.value = state["text"]
                    self._safe_update(self.sub_status)
                await asyncio.sleep(0.2)
            await task
        except Exception as exc:
            self._busy = False
            self.sub_btn.disabled = False
            self.sub_status.value = f"字幕处理失败：{exc}".split("\n")[0]
            self.sub_status.color = theme.WARN
            self._safe_update(self.sub_btn)
            self._safe_update(self.sub_status)
            return
        self._busy = False
        self.sub_btn.disabled = False
        mode_name = dict(video.SUBTITLE_MODES).get(mode, mode)
        self.sub_status.value = (f"已另存 {out_path.name}（{mode_name} · 字幕区域 "
                                 f"{box[2]} × {box[3]} px · 原视频未改动）")
        self.sub_status.color = theme.MUTED
        self._safe_update(self.sub_btn)
        self._safe_update(self.sub_status)
        self.ctx.toast(f"字幕处理完成：{out_path.name}")

    # ---------------------------------------------------------------- 工具
    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

    def on_show(self) -> None:
        self._ensure_caps()
        if self.enabled:
            self._render_stage()

    def on_resize(self) -> None:
        if self.enabled:
            self._render_stage()

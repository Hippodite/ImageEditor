"""日期页：读出拍摄时间，改成新的日期时间（可批量）。"""

from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import exif, pipeline
from ..widgets import ImageStrip, status_line
from .base import Feature

FORMATS = ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M", "%Y-%m-%dT%H:%M:%S")


def parse_exif_time(text: str):
    text = (text or "").strip()
    for fmt in FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


class DateFeature(Feature):
    id = "date"
    title = "日期"
    icon = ft.Icons.CALENDAR_MONTH
    hint = "修改拍摄时间"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = DatePage(ctx)
        return self.view.control


class DatePage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session
        self.moment = datetime.now().replace(second=0, microsecond=0)

        self.strip = ImageStrip(ctx, multiple=True, hint="可选多张，一起改成同一个时间")

        self.cur_original = theme.value("—")
        self.cur_digitized = theme.value("—")
        self.cur_file = theme.value("—")
        self.info_rows = ft.Column(
            [
                theme.kv_row("拍摄", self.cur_original),
                theme.kv_row("数字化", self.cur_digitized),
                theme.kv_row("文件", self.cur_file),
            ],
            spacing=10, tight=True,
        )

        self.date_btn = theme.secondary("", icon=ft.Icons.EVENT, on_click=self._open_date, expand=True)
        self.time_btn = theme.secondary("", icon=ft.Icons.SCHEDULE, on_click=self._open_time, expand=True)

        self.date_picker = ft.DatePicker(
            value=self.moment,
            first_date=datetime(1970, 1, 1),
            last_date=datetime(2100, 12, 31),
            on_change=self._on_date_picked,
            help_text="选择拍摄日期",
        )
        self.time_picker = ft.TimePicker(
            value=self.moment.time(),
            on_change=self._on_time_picked,
            help_text="选择拍摄时间",
        )

        self.shift_chips = []
        for label, delta in (("-1 天", timedelta(days=-1)), ("-1 小时", timedelta(hours=-1)),
                             ("+1 小时", timedelta(hours=1)), ("+1 天", timedelta(days=1))):
            chip = theme.chip(label, False, on_click=lambda e, d=delta: self._shift(d), width=76)
            self.shift_chips.append(chip)

        self.write_btn = theme.primary("写入日期", icon=ft.Icons.UPDATE, on_click=self._on_write)
        self.status = status_line()

        self.target_hint = theme.note("")

        self.control = ft.Column(
            [
                self.strip.control,
                theme.panel(ft.Column([theme.label("图片里的现有时间"), theme.hairline(),
                                       self.info_rows], spacing=10, tight=True)),
                theme.panel(ft.Column(
                    [
                        theme.label("改成"),
                        ft.Row([self.date_btn, self.time_btn], spacing=10),
                        ft.Row(self.shift_chips, spacing=8, scroll=ft.ScrollMode.AUTO),
                        self.target_hint,
                    ],
                    spacing=12, tight=True)),
                ft.Row([self.write_btn]),
                self.status,
                theme.note("会同时更新拍摄时间、数字化时间和文件修改时间；原图先留 .orig 备份。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.session.subscribe(self.refresh)
        self.refresh()

    # ---------------------------------------------------------------- 刷新
    def refresh(self) -> None:
        info = self.session.info()
        if info is None:
            self.cur_original.value = "先选一张图片"
            self.cur_digitized.value = "—"
            self.cur_file.value = "—"
        else:
            self.cur_original.value = exif.pretty_stamp(info.taken_at) or "没有记录"
            self.cur_digitized.value = exif.pretty_stamp(info.digitized_at) or "没有记录"
            self.cur_file.value = info.file_mtime or "—"
            parsed = parse_exif_time(info.best_datetime)
            if parsed:
                self.moment = parsed
        self._sync_buttons()
        self._safe_update(self.info_rows)

    def _sync_buttons(self) -> None:
        self.date_btn.content = self.moment.strftime("%Y-%m-%d")
        self.time_btn.content = self.moment.strftime("%H:%M")
        count = self.session.count
        if count > 1:
            self.target_hint.value = f"将写入当前选中的 {count} 张图片"
        elif count == 1:
            self.target_hint.value = f"将写入：{self.session.name_of()}"
        else:
            self.target_hint.value = "还没有选图片"
        self._safe_update(self.date_btn)
        self._safe_update(self.time_btn)
        self._safe_update(self.target_hint)

    # ---------------------------------------------------------------- 选择时间
    async def _open_date(self, _event=None) -> None:
        self.date_picker.value = self.moment
        self.ctx.page.show_dialog(self.date_picker)

    async def _open_time(self, _event=None) -> None:
        self.time_picker.value = self.moment.time()
        self.ctx.page.show_dialog(self.time_picker)

    def _on_date_picked(self, event) -> None:
        value = getattr(event.control, "value", None)
        if isinstance(value, datetime):
            self.moment = self.moment.replace(year=value.year, month=value.month, day=value.day)
        elif isinstance(value, str):
            parsed = parse_exif_time(value.replace("T", " "))
            if parsed:
                self.moment = self.moment.replace(year=parsed.year, month=parsed.month, day=parsed.day)
        self._sync_buttons()

    def _on_time_picked(self, event) -> None:
        value = getattr(event.control, "value", None)
        if isinstance(value, time):
            self.moment = self.moment.replace(hour=value.hour, minute=value.minute)
        elif isinstance(value, str):
            try:
                parts = value.split(":")
                self.moment = self.moment.replace(hour=int(parts[0]), minute=int(parts[1]))
            except Exception:
                pass
        self._sync_buttons()

    def _shift(self, delta: timedelta) -> None:
        self.moment = self.moment + delta
        self._sync_buttons()

    # ---------------------------------------------------------------- 写入
    async def _on_write(self, _event=None) -> None:
        if not self.session.files:
            self.ctx.toast("先选图片")
            return

        self.write_btn.disabled = True
        self.status.value = f"正在写入 {len(self.session.files)} 张…"
        self.status.color = theme.MUTED
        self._safe_update(self.write_btn)
        self._safe_update(self.status)

        try:
            results = await asyncio.to_thread(
                pipeline.apply_datetime,
                list(self.session.files), self.moment,
                android=self.ctx.is_android,
                export_dir=self.ctx.export_dir,
            )
        except Exception as exc:
            self.status.value = f"写入出错：{exc}"
            self.status.color = theme.WARN
            self.write_btn.disabled = False
            self._safe_update(self.write_btn)
            self._safe_update(self.status)
            return

        self.write_btn.disabled = False
        self.session.invalidate()
        if self.ctx.is_android:
            self.session.add_exports([r.exported for r in results if r.exported])

        ok = [r for r in results if r.ok]
        failed = [r for r in results if not r.ok]
        self.status.value = pipeline.summarize(results)
        self.status.color = theme.WARN if failed else theme.MUTED
        self._safe_update(self.write_btn)
        self._safe_update(self.status)

        if ok:
            self.ctx.toast(f"已写入 {self.moment.strftime('%Y-%m-%d %H:%M')}")
        if failed:
            self.ctx.toast(f"{failed[0].source.name} 失败：{failed[0].message}", error=True)

        self.refresh()
        self.session.notify()

    # ---------------------------------------------------------------- 工具
    def _safe_update(self, control) -> None:
        try:
            control.update()
        except Exception:
            pass

    def on_show(self) -> None:
        self.refresh()

    def on_resize(self) -> None:
        self._sync_buttons()
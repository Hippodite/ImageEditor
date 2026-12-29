"""位置信息页：读出现有坐标、按地名查坐标、写入新的 WGS-84 坐标。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import flet as ft

from .. import theme
from ..context import AppCtx
from ..core import coords, exif, geocode, pipeline
from ..widgets import ImageStrip, status_line
from .base import Feature


class LocationFeature(Feature):
    id = "location"
    title = "位置信息"
    icon = ft.Icons.LOCATION_ON
    hint = "给照片写入经纬度"

    def build(self, ctx: AppCtx) -> ft.Control:
        self.view = LocationPage(ctx)
        return self.view.control


class LocationPage:
    def __init__(self, ctx: AppCtx):
        self.ctx = ctx
        self.session = ctx.session

        self.strip = ImageStrip(ctx, multiple=True, hint="可选多张，一起写入同一个坐标")

        # ---- 现有信息 ----
        self.info_format = theme.value("—")
        self.info_camera = theme.value("—")
        self.info_time = theme.value("—")
        self.info_gps_main = theme.value("—")
        self.info_gps_sub = theme.note("")
        self.use_existing_btn = theme.quiet_button(
            "用图片里的坐标填充", icon=ft.Icons.MY_LOCATION, on_click=self._use_image_gps)

        self.info_rows = ft.Column(
            [
                theme.kv_row("格式", self.info_format),
                theme.kv_row("相机", self.info_camera),
                theme.kv_row("拍摄", self.info_time),
                theme.kv_row("坐标", ft.Column([self.info_gps_main, self.info_gps_sub],
                                               spacing=2, tight=True)),
                ft.Container(content=self.use_existing_btn, visible=False),
            ],
            spacing=10,
            tight=True,
        )
        self.use_existing_wrap = self.info_rows.controls[-1]

        # ---- 坐标输入 ----
        self.lat_field = theme.field("纬度", "27.947570 或 27°56'51.2\"N",
                                     on_change=self._on_coord_change,
                                     on_blur=self._on_coord_blur,
                                     on_submit=self._on_coord_blur)
        self.lon_field = theme.field("经度", "116.358110 或 116°21'29\"E",
                                     on_change=self._on_coord_change,
                                     on_blur=self._on_coord_blur,
                                     on_submit=self._on_coord_blur)

        self.system_chips: dict[str, ft.Container] = {}
        chips = []
        for key, label, width in ((coords.WGS84, "WGS-84", 88), (coords.GCJ02, "高德/腾讯", 96),
                                  (coords.BD09, "百度", 68)):
            chip = theme.chip(label, ctx.prefs.coord_system == key,
                              on_click=lambda e, k=key: self._set_system(k), width=width)
            self.system_chips[key] = chip
            chips.append(chip)

        self.system_note = theme.note("")

        self.place_field = theme.field("按地点查坐标", "长白山 / 天坛 / 西湖", dense=True,
                                       on_submit=self._on_query)
        self.query_btn = ft.IconButton(ft.Icons.SEARCH, icon_color=theme.ACCENT,
                                       tooltip="查坐标", on_click=self._on_query)

        # ---- 查询源（OpenStreetMap / 高德 / 自定义） ----
        self.query_source: str = ""
        self.source_chips: dict[str, ft.Container] = {}
        self.source_row = ft.Row([], spacing=8, run_spacing=8, wrap=True)
        self.source_note = theme.note("")

        self.amap_field = theme.field("高德 Web 服务 Key", "粘贴 lbs.amap.com 申请的 Key",
                                      value=ctx.prefs.amap_key, dense=True,
                                      on_submit=self._save_amap_key)
        self.amap_save_btn = theme.quiet_button(
            "保存", icon=ft.Icons.CHECK, on_click=lambda e: self._save_amap_key(e, notify=True))
        self.amap_box = ft.Column(
            [
                ft.Row([self.amap_field, self.amap_save_btn], spacing=6,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                theme.note("Key 只保存在本机；在高德开放平台 lbs.amap.com 创建「Web服务」类型的 Key 即可。"),
            ],
            spacing=6, tight=True, visible=False)

        # 自定义源弹窗里的控件（打开弹窗时再创建）
        self.dialog_list = ft.Column(spacing=8, tight=True)
        self.dialog_status = theme.note("")
        self.new_source_name = None
        self.new_source_url = None

        self.write_btn = theme.primary("写入位置", icon=ft.Icons.PLACE, on_click=self._on_write)
        self.status = status_line()

        self.control = ft.Column(
            [
                self.strip.control,
                theme.panel(ft.Column(
                    [theme.label("图片里的现有信息"), theme.hairline(), self.info_rows],
                    spacing=10, tight=True)),
                theme.panel(ft.Column(
                    [
                        theme.label("要写入的坐标"),
                        ft.Row([self.lat_field], spacing=0),
                        ft.Row([self.lon_field], spacing=0),
                        ft.Row(chips, spacing=8, scroll=ft.ScrollMode.AUTO),
                        self.system_note,
                        theme.hairline(),
                        ft.Row([self.place_field, self.query_btn], spacing=4,
                               vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        theme.hairline(),
                        ft.Column(
                            [theme.label("查询源"), self.source_row, self.amap_box, self.source_note],
                            spacing=8, tight=True),
                    ],
                    spacing=12, tight=True)),
                ft.Row([self.write_btn]),
                self.status,
                theme.note("写入的是 WGS-84，其它相册、地图都能正确识别；原图会先留一份 .orig 备份。"),
            ],
            spacing=theme.GAP,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        self.session.subscribe(self.refresh)
        self._sync_system_note()
        self._init_source()
        self.refresh()

    # ---------------------------------------------------------------- 刷新
    def refresh(self) -> None:
        info = self.session.info()
        if info is None:
            self.info_format.value = "先选一张图片"
            self.info_camera.value = "—"
            self.info_time.value = "—"
            self.info_gps_main.value = "—"
            self.info_gps_sub.value = ""
            self.use_existing_wrap.visible = False
        else:
            bits = [info.format or "?"]
            if info.width:
                bits.append(f"{info.width} × {info.height}")
                bits.append(f"{info.megapixels:.1f} MP")
            if info.error:
                bits = [info.error]
            self.info_format.value = " · ".join(bits)
            self.info_camera.value = info.camera or ("—" if not info.lens else info.lens)
            if info.camera and info.lens:
                self.info_camera.value = f"{info.camera} · {info.lens}"
            self.info_time.value = exif.pretty_stamp(info.best_datetime) or "—"
            if info.gps:
                self.info_gps_main.value = info.gps.as_text()
                self.info_gps_sub.value = f"{info.gps.as_dms()} · {info.gps.datum}"
                self.use_existing_wrap.visible = True
            else:
                self.info_gps_main.value = "还没有坐标"
                self.info_gps_sub.value = "写入后这里会显示读回来的结果"
                self.use_existing_wrap.visible = False
        self._safe_update(self.info_rows)

    # ---------------------------------------------------------------- 坐标输入
    def _set_system(self, key: str) -> None:
        for name, chip in self.system_chips.items():
            selected = name == key
            chip.bgcolor = theme.ACCENT_SOFT if selected else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if selected else theme.LINE)
            text = chip.content
            text.color = theme.ACCENT if selected else theme.INK_SOFT
            text.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_400
        asyncio.create_task(self.ctx.prefs.set_system(key))
        self._sync_system_note()
        self._refresh_parse_hint()

    def _sync_system_note(self) -> None:
        system = self.ctx.prefs.coord_system
        if system == coords.WGS84:
            self.system_note.value = "直接写 GPS 原始坐标，无人机、相机、国外照片用这个。"
        elif system == coords.GCJ02:
            self.system_note.value = "从高德 / 腾讯 / 谷歌中国复制的坐标会自动纠偏回 WGS-84。"
        else:
            self.system_note.value = "从百度地图复制的坐标会自动纠偏回 WGS-84。"
        self._safe_update(self.system_note)
        self._safe_update(self.system_chips[system])

    def _refresh_parse_hint(self) -> None:
        for field, is_lat in ((self.lat_field, True), (self.lon_field, False)):
            raw = (field.value or "").strip()
            if not raw:
                field.helper = None
                field.error = None
                continue
            try:
                parsed = coords.parse_coord(raw)
                field.helper = f"= {coords.format_decimal(parsed)}（{coords.to_dms_text(parsed, is_lat)}）"
                field.error = None
            except Exception as exc:
                field.error = str(exc)
                field.helper = None
        self._safe_update(self.lat_field)
        self._safe_update(self.lon_field)

    def _on_coord_change(self, _event=None) -> None:
        self._refresh_parse_hint()

    def _on_coord_blur(self, event) -> None:
        """离开输入框就自动变成十进制，不再需要"转十进制"按钮。"""
        field = event.control
        raw = (field.value or "").strip()
        if not raw:
            return
        try:
            parsed = coords.parse_coord(raw)
        except Exception:
            return
        field.value = coords.format_decimal(parsed)
        field.error = None
        field.helper = coords.to_dms_text(parsed, field is self.lat_field)
        self._safe_update(field)

    def _use_image_gps(self, _event=None) -> None:
        info = self.session.info()
        if not info or not info.gps:
            self.ctx.toast("这张图片里没有坐标", error=True)
            return
        self.lat_field.value = coords.format_decimal(info.gps.lat)
        self.lon_field.value = coords.format_decimal(info.gps.lon)
        self._set_system(coords.WGS84)
        self._refresh_parse_hint()

    # ---------------------------------------------------------------- 查询源
    def _init_source(self) -> None:
        sources = list(self.ctx.prefs.custom_sources)
        valid = {"osm", "amap", "wiki"} | {geocode.SOURCE_CUSTOM_PREFIX + s["name"] for s in sources}
        source = self.ctx.prefs.query_source or "osm"
        if source not in valid:
            source = "osm"
        self.query_source = source
        self._rebuild_source_row()
        self._sync_source_ui()

    def _rebuild_source_row(self) -> None:
        chips: list[ft.Control] = []
        self.source_chips = {}
        entries = [("osm", "OpenStreetMap", 122), ("amap", "高德地图", 74)]
        for item in self.ctx.prefs.custom_sources:
            label = item["name"]
            entries.append((geocode.SOURCE_CUSTOM_PREFIX + label, label,
                            max(64, 14 * len(label) + 20)))
        for key, label, width in entries:
            chip = theme.chip(label, self.query_source == key,
                              on_click=lambda e, k=key: self._set_source(k), width=width, pad=8)
            self.source_chips[key] = chip
            chips.append(chip)
        chips.append(ft.IconButton(
            ft.Icons.ADD, icon_size=18, icon_color=theme.ACCENT,
            tooltip="添加 / 管理自定义搜索源", on_click=self._open_sources_dialog, padding=4))
        self.source_row.controls = chips
        self._safe_update(self.source_row)

    def _paint_source_chips(self) -> None:
        for key, chip in self.source_chips.items():
            selected = key == self.query_source
            chip.bgcolor = theme.ACCENT_SOFT if selected else theme.SURFACE
            chip.border = ft.Border.all(1, theme.ACCENT_LINE if selected else theme.LINE)
            chip.content.color = theme.ACCENT if selected else theme.INK_SOFT
            chip.content.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_400
            self._safe_update(chip)

    def _set_source(self, key: str) -> None:
        self.query_source = key
        self._paint_source_chips()
        self._sync_source_ui()
        asyncio.create_task(self.ctx.prefs.set_query_source(key))

    def _sync_source_ui(self) -> None:
        source = self.query_source or "osm"
        self.source_note.color = theme.MUTED
        if source == geocode.SOURCE_AMAP:
            self.source_note.value = "高德地图：国内数据最准；查到的 GCJ-02 坐标会自动纠偏成 WGS-84 再填入。"
        elif source.startswith(geocode.SOURCE_CUSTOM_PREFIX):
            name = source[len(geocode.SOURCE_CUSTOM_PREFIX):]
            entry = next((s for s in self.ctx.prefs.custom_sources if s.get("name") == name), None)
            template = entry.get("url", "") if entry else ""
            self.source_note.value = f"自定义源「{name}」：{template}（返回的坐标按 WGS-84 处理）"
        else:
            self.source_note.value = "OpenStreetMap：全球通用；国内查不到时会自动兜底中文维基 / DeepSeek。"
        self.amap_box.visible = source == geocode.SOURCE_AMAP
        self._safe_update(self.source_note)
        self._safe_update(self.amap_box)

    def _save_amap_key(self, _event=None, notify: bool = False) -> None:
        value = (self.amap_field.value or "").strip()
        self.amap_field.value = value
        self.ctx.prefs.amap_key = value
        asyncio.create_task(self.ctx.prefs.set_amap_key(value))
        self._safe_update(self.amap_field)
        if notify:
            self.ctx.toast("已保存高德 Key" if value else "已清空高德 Key")

    # ---- 自定义源弹窗 ----
    def _open_sources_dialog(self, _event=None) -> None:
        self.new_source_name = theme.field("名称", "例如：我的地图服务", dense=True)
        self.new_source_url = theme.field("URL 模板（{q} 代表地名）",
                                          "https://api.example.com/geocode?q={q}&key=xxx", dense=True)
        self.dialog_status.value = ""
        self._refresh_dialog_list()
        content = ft.Container(
            width=320,
            content=ft.Column(
                [
                    theme.label("已添加的自定义源"),
                    self.dialog_list,
                    theme.hairline(),
                    theme.label("添加新源"),
                    self.new_source_name,
                    self.new_source_url,
                    theme.note("只要返回的 JSON 里任意一层有 lat/lon（或 latitude/longitude/lng）字段就能识别。"),
                    self.dialog_status,
                ],
                spacing=10, tight=True),
        )
        dialog = ft.AlertDialog(
            modal=True,
            scrollable=True,
            title=ft.Text("自定义搜索源", size=17, weight=ft.FontWeight.W_600, color=theme.INK),
            content=content,
            bgcolor=theme.SURFACE,
            actions=[
                theme.quiet_button("关闭", on_click=lambda e: self.ctx.page.pop_dialog()),
                theme.secondary("添加", icon=ft.Icons.ADD, on_click=self._add_custom_source),
            ],
        )
        self.ctx.page.show_dialog(dialog)

    def _refresh_dialog_list(self) -> None:
        rows: list[ft.Control] = []
        for item in self.ctx.prefs.custom_sources:
            name, url = item.get("name", ""), item.get("url", "")
            rows.append(ft.Row(
                [
                    ft.Container(expand=True, content=ft.Column(
                        [theme.body(name, size=13), theme.note(url)], spacing=2, tight=True)),
                    theme.icon_action(ft.Icons.DELETE_OUTLINE, "删除", color=theme.WARN, size=18,
                                      on_click=lambda e, n=name: self._remove_custom_source(n)),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ))
        if not rows:
            rows.append(theme.note("还没有自定义源，在下面添加一个。"))
        self.dialog_list.controls = rows
        self._safe_update(self.dialog_list)

    def _add_custom_source(self, _event=None) -> None:
        name = (self.new_source_name.value or "").strip() if self.new_source_name else ""
        url = (self.new_source_url.value or "").strip() if self.new_source_url else ""
        reserved = {"OpenStreetMap", "高德地图", "中文维基"} | {
            s.get("name") for s in self.ctx.prefs.custom_sources}
        error = ""
        if not name:
            error = "先填一个名称"
        elif name in reserved:
            error = "名称和已有查询源重复了"
        elif not url.lower().startswith(("http://", "https://")):
            error = "URL 要以 http:// 或 https:// 开头"
        elif "{q}" not in url:
            error = "URL 里要包含 {q} 作为地名占位符，例如 …/search?q={q}"
        if error:
            self.dialog_status.value = error
            self.dialog_status.color = theme.WARN
            self._safe_update(self.dialog_status)
            return
        sources = list(self.ctx.prefs.custom_sources) + [{"name": name, "url": url}]
        self.ctx.prefs.custom_sources = sources
        asyncio.create_task(self.ctx.prefs.set_custom_sources(sources))
        self.new_source_name.value = ""
        self.new_source_url.value = ""
        self.dialog_status.value = f"已添加「{name}」，并设为当前查询源"
        self.dialog_status.color = theme.MUTED
        self._safe_update(self.new_source_name)
        self._safe_update(self.new_source_url)
        self._safe_update(self.dialog_status)
        self._rebuild_source_row()
        self._set_source(geocode.SOURCE_CUSTOM_PREFIX + name)
        self._refresh_dialog_list()

    def _remove_custom_source(self, name: str) -> None:
        sources = [s for s in self.ctx.prefs.custom_sources if s.get("name") != name]
        self.ctx.prefs.custom_sources = sources
        asyncio.create_task(self.ctx.prefs.set_custom_sources(sources))
        self.dialog_status.value = f"已删除「{name}」"
        self.dialog_status.color = theme.MUTED
        self._safe_update(self.dialog_status)
        self._rebuild_source_row()
        if self.query_source == geocode.SOURCE_CUSTOM_PREFIX + name:
            self._set_source("osm")
        else:
            self._paint_source_chips()
            self._sync_source_ui()
        self._refresh_dialog_list()

    # ---------------------------------------------------------------- 地名查询
    async def _on_query(self, _event=None) -> None:
        place = (self.place_field.value or "").strip()
        if not place:
            self.ctx.toast("先输入地点，例如：长白山")
            return
        source = self.query_source or geocode.SOURCE_OSM
        amap_key = (self.amap_field.value or "").strip()
        if source == geocode.SOURCE_AMAP and not amap_key:
            self.source_note.value = "先在上面填高德 Web 服务 Key 并点保存，再查询。"
            self.source_note.color = theme.WARN
            self._safe_update(self.source_note)
            self.ctx.toast("先填高德 Key", error=True)
            return
        if source == geocode.SOURCE_AMAP:
            self._save_amap_key()
        label = geocode.source_label(source, self.ctx.prefs.custom_sources)
        self.query_btn.disabled = True
        self.status.value = f"正在用「{label}」查「{place}」…"
        self.status.color = theme.MUTED
        self._safe_update(self.query_btn)
        self._safe_update(self.status)
        try:
            lat, lon, src_name = await asyncio.to_thread(
                geocode.query_location, place, source,
                amap_key=amap_key, custom_sources=list(self.ctx.prefs.custom_sources))
            self.lat_field.value = coords.format_decimal(lat)
            self.lon_field.value = coords.format_decimal(lon)
            self._set_system(coords.WGS84)
            self._refresh_parse_hint()
            self.status.value = f"已从「{src_name}」查到，可直接写入"
            self.status.color = theme.MUTED
        except Exception as exc:
            self.status.value = f"没查到：{exc}".split("\n")[0]
            self.status.color = theme.WARN
        finally:
            self.query_btn.disabled = False
            self._safe_update(self.query_btn)
            self._safe_update(self.status)

    # ---------------------------------------------------------------- 写入
    def _read_coords(self):
        lat = coords.parse_coord(self.lat_field.value)
        lon = coords.parse_coord(self.lon_field.value)
        coords.validate(lat, lon)
        return lat, lon

    async def _on_write(self, _event=None) -> None:
        if not self.session.files:
            self.ctx.toast("先选图片")
            return
        try:
            lat, lon = self._read_coords()
        except Exception as exc:
            self.ctx.toast(f"坐标有问题：{exc}", error=True)
            return

        system = self.ctx.prefs.coord_system
        wgs_lat, wgs_lon = coords.to_wgs84(lat, lon, system)

        self.write_btn.disabled = True
        self.status.value = f"正在写入 {len(self.session.files)} 张…"
        self.status.color = theme.MUTED
        self._safe_update(self.write_btn)
        self._safe_update(self.status)

        try:
            results = await asyncio.to_thread(
                pipeline.apply_location,
                list(self.session.files), wgs_lat, wgs_lon,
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
        exports = [r.exported for r in results if r.exported]
        self.session.add_exports(exports)

        ok = [r for r in results if r.ok]
        failed = [r for r in results if not r.ok]
        self.status.value = pipeline.summarize(results)
        self.status.color = theme.WARN if failed else theme.MUTED

        if ok:
            self._clear_inputs()
            self.ctx.toast(f"写入成功：{coords.format_decimal(wgs_lat)}, {coords.format_decimal(wgs_lon)}")
        if failed:
            self.ctx.toast(f"{failed[0].source.name} 失败：{failed[0].message}", error=True)

        self._safe_update(self.write_btn)
        self._safe_update(self.status)
        self.refresh()
        self.session.notify()

    def _clear_inputs(self) -> None:
        """用户要求：写成功后自动清空输入项。"""
        self.lat_field.value = ""
        self.lon_field.value = ""
        self.place_field.value = ""
        for field in (self.lat_field, self.lon_field):
            field.helper = None
            field.error = None
        self._safe_update(self.lat_field)
        self._safe_update(self.lon_field)
        self._safe_update(self.place_field)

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
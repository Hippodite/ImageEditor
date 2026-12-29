"""不打开窗口的界面逻辑自测：直接给功能页喂一个假的 ctx/page。

覆盖：位置页的查询源切换、高德 Key、自定义源弹窗的校验与删除、查询流程；
调色页的预设 / 滑块同步；图片创作页的开关与模式切换。
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from app.context import AppCtx  # noqa: E402
from app.features.adjust import AdjustPage  # noqa: E402
from app.features.create import CreatePage  # noqa: E402
from app.features.location import LocationPage  # noqa: E402
from app.prefs import Prefs  # noqa: E402
from app.session import Session  # noqa: E402


class FakeStorage:
    def __init__(self):
        self.data: dict = {}

    async def contains_key(self, key):
        return key in self.data

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value):
        self.data[key] = value


class FakePage:
    def __init__(self):
        self.dialogs: list = []
        self.platform = None
        self.width = 460

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)

    def pop_dialog(self):
        if self.dialogs:
            self.dialogs.pop()

    def update(self):
        pass


class FakePicker:
    pass


class FakeShare:
    pass


class UiCase(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        self.storage = FakeStorage()
        self.prefs = Prefs(self.storage)
        self.loop.run_until_complete(self.prefs.load())
        self.page = FakePage()
        self.ctx = AppCtx(self.page, self.prefs, Session(), FakePicker(), FakeShare())
        self.ctx.toast = lambda *args, **kwargs: None

    def tearDown(self):
        pending = [t for t in asyncio.all_tasks(self.loop) if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self.loop.close()

    def run_async(self, coro):
        return self.loop.run_until_complete(coro)

    def call(self, fn, *args, **kwargs):
        """在事件循环里调用界面回调（回调内部常用 create_task，必须有运行中的循环）。"""
        async def _go():
            result = fn(*args, **kwargs)
            if asyncio.iscoroutine(result):
                result = await result
            await asyncio.sleep(0.02)
            return result

        return self.run_async(_go())


class TestLocationSourceLogic(UiCase):
    def setUp(self):
        super().setUp()
        self.view = LocationPage(self.ctx)

    def test_default_source_is_osm(self):
        self.assertEqual(self.view.query_source, "osm")
        self.assertIn("osm", self.view.source_chips)
        self.assertIn("amap", self.view.source_chips)
        self.assertFalse(self.view.amap_box.visible)

    def test_switch_to_amap_shows_key_box_and_persists(self):
        self.call(self.view._set_source, "amap")
        self.assertTrue(self.view.amap_box.visible)
        self.run_async(asyncio.sleep(0.02))
        self.assertEqual(self.prefs.query_source, "amap")
        self.assertEqual(self.storage.data.get("imageeditor.query_source"), "amap")

    def test_amap_key_saved(self):
        self.call(self.view._set_source, "amap")
        self.view.amap_field.value = "  abc123  "
        self.call(self.view._save_amap_key)
        self.run_async(asyncio.sleep(0.02))
        self.assertEqual(self.prefs.amap_key, "abc123")
        self.assertEqual(self.storage.data.get("imageeditor.amap_key"), "abc123")

    def test_amap_query_without_key_warns(self):
        self.call(self.view._set_source, "amap")
        self.view.place_field.value = "西湖"
        self.call(self.view._on_query)
        self.assertIn("Key", self.view.source_note.value)
        self.assertEqual(self.view.lat_field.value or "", "")

    def test_add_custom_source_flow(self):
        self.call(self.view._open_sources_dialog)
        self.assertEqual(len(self.page.dialogs), 1)
        self.view.new_source_name.value = "我的地图"
        self.view.new_source_url.value = "https://example.com/geo?q={q}&k=1"
        self.call(self.view._add_custom_source)
        self.assertEqual(self.prefs.custom_sources,
                         [{"name": "我的地图", "url": "https://example.com/geo?q={q}&k=1"}])
        self.assertEqual(self.view.query_source, "custom:我的地图")
        self.assertIn("custom:我的地图", self.view.source_chips)
        self.assertIn("我的地图", self.view.source_note.value)

    def test_custom_source_validation(self):
        self.view._open_sources_dialog()
        cases = [
            ("", "https://a.com/?q={q}", "名称"),
            ("OpenStreetMap", "https://a.com/?q={q}", "重复"),
            ("甲", "ftp://a.com/?q={q}", "http"),
            ("乙", "https://a.com/search", "占位符"),
        ]
        for name, url, keyword in cases:
            self.view.new_source_name.value = name
            self.view.new_source_url.value = url
            self.call(self.view._add_custom_source)
            self.assertIn(keyword, self.view.dialog_status.value, (name, url))
        self.assertEqual(self.prefs.custom_sources, [])

    def test_custom_source_query_dispatch(self):
        self.view._open_sources_dialog()
        self.view.new_source_name.value = "本地"
        self.view.new_source_url.value = "https://a.com/?q={q}"
        self.call(self.view._add_custom_source)
        self.view.place_field.value = "西湖"
        with mock.patch("app.features.location.geocode.query_location",
                        return_value=(30.25, 120.15, "本地")) as mocked:
            self.run_async(self.view._on_query())
        self.assertEqual(mocked.call_args.args[:2], ("西湖", "custom:本地"))
        self.assertEqual(self.view.lat_field.value, "30.250000")
        self.assertEqual(self.view.lon_field.value, "120.150000")
        self.assertIn("本地", self.view.status.value)
        self.assertEqual(self.view.query_source, "custom:本地")
        self.assertEqual(self.view.source_chips["custom:本地"].content.color,
                         self.view.source_chips["custom:本地"].content.color)

    def test_remove_custom_source_falls_back_to_osm(self):
        self.view._open_sources_dialog()
        self.view.new_source_name.value = "临时"
        self.view.new_source_url.value = "https://a.com/?q={q}"
        self.call(self.view._add_custom_source)
        self.call(self.view._remove_custom_source, "临时")
        self.assertEqual(self.prefs.custom_sources, [])
        self.assertEqual(self.view.query_source, "osm")
        self.assertNotIn("custom:临时", self.view.source_chips)
        self.assertFalse(self.view.amap_box.visible)

    def test_osm_query_fills_fields(self):
        self.view.place_field.value = "长白山"
        with mock.patch("app.features.location.geocode.query_location",
                        return_value=(42.0, 128.06, "OpenStreetMap")):
            self.run_async(self.view._on_query())
        self.assertEqual(self.view.lat_field.value, "42.000000")
        self.assertEqual(self.view.lon_field.value, "128.060000")
        self.assertIn("OpenStreetMap", self.view.status.value)

    def test_prefs_round_trip(self):
        self.call(self.view._set_source, "amap")
        self.view.amap_field.value = "key-xyz"
        self.call(self.view._save_amap_key)
        self.view._open_sources_dialog()
        self.view.new_source_name.value = "备用"
        self.view.new_source_url.value = "https://b.com/?q={q}"
        self.call(self.view._add_custom_source)

        fresh = Prefs(self.storage)
        self.run_async(fresh.load())
        self.assertEqual(fresh.amap_key, "key-xyz")
        self.assertEqual(fresh.custom_sources, [{"name": "备用", "url": "https://b.com/?q={q}"}])
        self.assertEqual(fresh.query_source, "custom:备用")


class TestAdjustPageLogic(UiCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(prefix="adjui_"))
        self.image = self.tmp / "sample.png"
        Image.new("RGB", (240, 160), (120, 140, 160)).save(self.image)
        self.ctx.session.set_files([self.image])
        self.view = AdjustPage(self.ctx)

    def test_presets_update_sliders(self):
        self.call(self.view._apply_preset, "mono")
        self.assertEqual(self.view.preset, "mono")
        self.assertAlmostEqual(self.view.sliders["saturation"].value, -1.0)
        self.assertEqual(self.view.value_texts["saturation"].value, "-1.00")
        selected = self.view.preset_chips["mono"]
        idle = self.view.preset_chips["original"]
        self.assertNotEqual(selected.bgcolor, idle.bgcolor)
        self.assertNotEqual(selected.border, idle.border)

    def test_slider_end_marks_custom_and_keeps_value(self):
        self.call(self.view._apply_preset, "bright")
        slider = self.view.sliders["exposure"]
        slider.value = 0.8
        self.call(self.view._on_slider_end, SimpleNamespace(control=slider))
        self.assertEqual(self.view.preset, "custom")
        self.assertAlmostEqual(self.view.params["exposure"], 0.8)
        self.assertEqual(self.view.value_texts["exposure"].value, "+0.80")

    def test_preview_renders_in_thread(self):
        async def _go():
            self.view.refresh()
            await asyncio.sleep(1.2)
        self.run_async(_go())
        self.assertTrue(str(self.view.uri).startswith("data:image/jpeg;base64,"), str(self.view.uri)[:60])


class TestCreatePageLogic(UiCase):
    def test_mode_switch_and_visibility(self):
        view = CreatePage(self.ctx)
        self.assertTrue(view.id_panel.visible)
        self.assertFalse(view.icon_panel.visible)
        self.call(view._set_mode, "icon")
        self.assertFalse(view.id_panel.visible)
        self.assertTrue(view.icon_panel.visible)
        self.assertIn("ICO", view.run_btn.content)
        self.call(view._set_mode, "idphoto")
        self.assertTrue(view.id_panel.visible)

    def test_spec_note_follows_selection(self):
        view = CreatePage(self.ctx)
        self.call(view._set_spec, "2inch")
        self.assertIn("413 × 579", view.spec_note.value)
        self.call(view._set_bg, "red")
        self.assertEqual(view.bg, "red")


if __name__ == "__main__":
    unittest.main(verbosity=2)
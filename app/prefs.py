"""本地偏好：深色模式、功能排序、坐标系、裁剪比例。

统一走 Flet 的 SharedPreferences（手机上是 SharedPreferences，桌面上是本地文件），
键名统一加前缀，避免和以后别的设置撞车。
"""

from __future__ import annotations

import json
from typing import Any, Optional

import flet as ft

from .core import coords

PREFIX = "imageeditor."

KEY_RAIL = PREFIX + "rail_expanded"
KEY_THEME = PREFIX + "dark_mode"
KEY_ORDER = PREFIX + "feature_order"
KEY_SYSTEM = PREFIX + "coord_system"
KEY_RATIO = PREFIX + "crop_ratio"
KEY_FIRST_RUN = PREFIX + "seen_intro"
KEY_QUERY_SOURCE = PREFIX + "query_source"
KEY_AMAP_KEY = PREFIX + "amap_key"
KEY_CUSTOM_SOURCES = PREFIX + "custom_sources"
KEY_LAST_FOLDER = PREFIX + "last_folder"


class Prefs:
    def __init__(self, storage: ft.SharedPreferences):
        self._storage = storage
        self.rail_expanded: bool = True
        self.dark_mode: bool = False
        self.order: Optional[list[str]] = None
        self.coord_system: str = coords.WGS84
        self.crop_ratio: str = "1:1"
        self.first_run: bool = True
        self.query_source: str = "osm"
        self.amap_key: str = ""
        self.custom_sources: list[dict] = []
        self.last_folder: str = ""

    async def _get(self, key: str, default: Any = None) -> Any:
        try:
            exists = await self._storage.contains_key(key)
            if not exists:
                return default
            return await self._storage.get(key)
        except Exception:
            return default

    async def _set(self, key: str, value: Any) -> None:
        try:
            await self._storage.set(key, value)
        except Exception:
            pass

    async def load(self) -> None:
        rail = await self._get(KEY_RAIL, True)
        self.rail_expanded = bool(rail)

        dark = await self._get(KEY_THEME, False)
        self.dark_mode = bool(dark)

        raw_order = await self._get(KEY_ORDER, None)
        if isinstance(raw_order, str) and raw_order:
            try:
                parsed = json.loads(raw_order)
                if isinstance(parsed, list):
                    self.order = [str(item) for item in parsed]
            except Exception:
                self.order = None
        elif isinstance(raw_order, list):
            self.order = [str(item) for item in raw_order]

        system = await self._get(KEY_SYSTEM, coords.WGS84)
        if system in (coords.WGS84, coords.GCJ02, coords.BD09):
            self.coord_system = system

        ratio = await self._get(KEY_RATIO, "1:1")
        if isinstance(ratio, str):
            self.crop_ratio = ratio

        seen = await self._get(KEY_FIRST_RUN, False)
        self.first_run = not bool(seen)

        source = await self._get(KEY_QUERY_SOURCE, "osm")
        if isinstance(source, str) and source:
            self.query_source = source

        amap_key = await self._get(KEY_AMAP_KEY, "")
        if isinstance(amap_key, str):
            self.amap_key = amap_key

        raw_sources = await self._get(KEY_CUSTOM_SOURCES, None)
        self.custom_sources = _parse_custom_sources(raw_sources)

        last_folder = await self._get(KEY_LAST_FOLDER, "")
        if isinstance(last_folder, str):
            self.last_folder = last_folder

    async def set_rail(self, expanded: bool) -> None:
        self.rail_expanded = expanded
        await self._set(KEY_RAIL, expanded)

    async def set_dark(self, dark: bool) -> None:
        self.dark_mode = bool(dark)
        await self._set(KEY_THEME, bool(dark))

    async def set_order(self, order: list[str]) -> None:
        self.order = list(order)
        await self._set(KEY_ORDER, json.dumps(self.order, ensure_ascii=False))

    async def set_system(self, system: str) -> None:
        self.coord_system = system
        await self._set(KEY_SYSTEM, system)

    async def set_ratio(self, ratio: str) -> None:
        self.crop_ratio = ratio
        await self._set(KEY_RATIO, ratio)

    async def mark_intro_seen(self) -> None:
        self.first_run = False
        await self._set(KEY_FIRST_RUN, True)

    async def set_query_source(self, source: str) -> None:
        self.query_source = source
        await self._set(KEY_QUERY_SOURCE, source)

    async def set_amap_key(self, key: str) -> None:
        self.amap_key = (key or "").strip()
        await self._set(KEY_AMAP_KEY, self.amap_key)

    async def set_custom_sources(self, sources: list[dict]) -> None:
        self.custom_sources = [dict(item) for item in sources]
        await self._set(KEY_CUSTOM_SOURCES, json.dumps(self.custom_sources, ensure_ascii=False))

    async def set_last_folder(self, folder: str) -> None:
        self.last_folder = str(folder or "")
        await self._set(KEY_LAST_FOLDER, self.last_folder)


def _parse_custom_sources(raw: Any) -> list[dict]:
    """自定义搜索源列表：[{"name": ..., "url": ...}]，解析失败就当没有。"""
    data = raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    result: list[dict] = []
    if isinstance(data, list):
        seen = set()
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            url = str(item.get("url") or "").strip()
            if not name or not url or name in seen:
                continue
            seen.add(name)
            result.append({"name": name, "url": url})
    return result

"""按地名查坐标：支持多个查询源，返回统一为 WGS-84。

查询源
------
* ``osm``   OpenStreetMap（Nominatim）为主，查不到时自动兜底中文维基、DeepSeek（可选）。
* ``amap``  高德地图（国内数据最全，需要用户自己的「Web 服务」Key），返回 GCJ-02 自动纠偏。
* ``wiki``  中文维基百科（只查条目名称对应的坐标）。
* ``custom:<名称>`` 自定义搜索源：用户给一个带 ``{q}`` 的 URL 模板，
  返回的 JSON 里任意一层出现 lat/lon（或 latitude/longitude/lng）字段就能识别。
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Optional

from . import coords

USER_AGENT = "ImageEditor/2.1 (personal photo tool)"

SOURCE_OSM = "osm"
SOURCE_AMAP = "amap"
SOURCE_WIKI = "wiki"
SOURCE_CUSTOM_PREFIX = "custom:"

SOURCE_LABELS = {
    SOURCE_OSM: "OpenStreetMap",
    SOURCE_AMAP: "高德地图",
    SOURCE_WIKI: "中文维基",
}


def _http_json(url: str, headers=None, timeout: float = 12.0):
    request = urllib.request.Request(url, headers=headers or {"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "ignore"))


# --------------------------------------------------------------------------
# 各查询源
# --------------------------------------------------------------------------

def nominatim(place: str):
    """OpenStreetMap Nominatim：全球覆盖，国内乡镇数据偏少。返回 WGS-84。"""
    query = urllib.parse.quote(place)
    url = (
        "https://nominatim.openstreetmap.org/search"
        f"?format=json&limit=1&accept-language=zh-CN&q={query}"
    )
    data = _http_json(url, headers={"User-Agent": USER_AGENT + " (nominatim)"})
    if data:
        return float(data[0]["lat"]), float(data[0]["lon"])
    return None


def wikipedia(place: str):
    """中文维基百科条目坐标。返回 WGS-84。"""
    query = urllib.parse.quote(place)
    url = (
        "https://zh.wikipedia.org/w/api.php?action=query&prop=coordinates"
        f"&titles={query}&format=json&redirects=1"
    )
    data = _http_json(url)
    pages = (data.get("query") or {}).get("pages") or {}
    for page in pages.values():
        points = page.get("coordinates")
        if points:
            return float(points[0]["lat"]), float(points[0]["lon"])
    return None


def amap(place: str, key: str):
    """高德地理编码 API。返回的是 GCJ-02，这里纠偏成 WGS-84 再返回。"""
    key = (key or "").strip()
    if not key:
        raise ValueError("还没有填高德 Key：到 lbs.amap.com 注册开发者，创建「Web服务」类型的 Key 后粘贴进来")
    query = urllib.parse.quote(place)
    url = f"https://restapi.amap.com/v3/geocode/geo?address={query}&output=JSON&key={urllib.parse.quote(key)}"
    data = _http_json(url)
    if str(data.get("status")) != "1":
        info = data.get("info") or "未知错误"
        raise RuntimeError(f"高德返回错误：{info}（Key 是否正确、是否「Web服务」类型？）")
    geocodes = data.get("geocodes") or []
    if not geocodes:
        return None
    location = (geocodes[0].get("location") or "").strip()
    if "," not in location:
        return None
    lon_text, lat_text = location.split(",", 1)
    g_lat, g_lon = float(lat_text), float(lon_text)
    return coords.to_wgs84(g_lat, g_lon, coords.GCJ02)


_LAT_KEYS = ("lat", "latitude", "lat_deg", "wgs_lat", "gps_lat")
_LON_KEYS = ("lon", "lng", "longitude", "lon_deg", "lng_deg", "wgs_lon", "gps_lon")


def find_latlon(obj):
    """在任意 JSON 结构里递归找一组合法的 (lat, lon)。"""
    if isinstance(obj, dict):
        lowered = {str(k).lower(): v for k, v in obj.items()}
        lat_value = next((lowered[k] for k in _LAT_KEYS if k in lowered), None)
        lon_value = next((lowered[k] for k in _LON_KEYS if k in lowered), None)
        if lat_value is not None and lon_value is not None:
            try:
                lat, lon = float(lat_value), float(lon_value)
                if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                    return lat, lon
            except (TypeError, ValueError):
                pass
        for value in obj.values():
            found = find_latlon(value)
            if found:
                return found
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found = find_latlon(item)
            if found:
                return found
    return None


def build_custom_url(template: str, place: str) -> str:
    template = (template or "").strip()
    quoted = urllib.parse.quote(place)
    if "{q}" in template:
        return template.replace("{q}", quoted)
    return template + quoted


def custom(place: str, url_template: str):
    """自定义搜索源：按 URL 模板请求，从返回的 JSON 里找 lat/lon（按 WGS-84 处理）。"""
    if not (url_template or "").strip():
        raise ValueError("自定义搜索源没有填 URL 模板")
    url = build_custom_url(url_template, place)
    data = _http_json(url)
    found = find_latlon(data)
    if found:
        return found
    raise RuntimeError("返回内容里没有找到经纬度字段（需要 lat/lon 或 latitude/longitude）")


def deepseek(place: str):
    """可选：设置环境变量 DEEPSEEK_API_KEY 后启用，返回 WGS-84。"""
    key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        return None
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是地理坐标助手，只返回 JSON。格式：{\"lat\": 数字, \"lon\": 数字}。"
                    "坐标必须是 WGS-84。不确定就返回 {\"lat\": null, \"lon\": null}。"
                ),
            },
            {"role": "user", "content": f"地点：{place}"},
        ],
        "temperature": 0,
    }
    request = urllib.request.Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8", "ignore"))
    content = data["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, re.S)
    if not match:
        return None
    obj = json.loads(match.group(0))
    if obj.get("lat") is None or obj.get("lon") is None:
        return None
    return float(obj["lat"]), float(obj["lon"])


#: OpenStreetMap 模式下的兜底链（任意一级成功就返回）；存函数名，运行时再取，
#: 这样测试里可以单独替换某一级。
FALLBACK_CHAIN = (
    ("OpenStreetMap", "nominatim"),
    ("中文维基", "wikipedia"),
    ("DeepSeek", "deepseek"),
)


def source_label(source: str, custom_sources: Optional[list[dict]] = None) -> str:
    if source in SOURCE_LABELS:
        return SOURCE_LABELS[source]
    if source.startswith(SOURCE_CUSTOM_PREFIX):
        name = source[len(SOURCE_CUSTOM_PREFIX):]
        return name or "自定义源"
    return source


def query_location(place: str, source: str = SOURCE_OSM, *,
                   amap_key: str = "",
                   custom_sources: Optional[list[dict]] = None):
    """按指定查询源查坐标，返回 ``(lat, lon, 来源名称)``，坐标保证是 WGS-84。"""
    place = (place or "").strip()
    if not place:
        raise ValueError("地点不能为空")
    source = source or SOURCE_OSM

    if source == SOURCE_AMAP:
        result = amap(place, amap_key)
        if not result:
            raise RuntimeError("高德地图没有查到这个地方")
        return result[0], result[1], SOURCE_LABELS[SOURCE_AMAP]

    if source == SOURCE_WIKI:
        result = wikipedia(place)
        if not result:
            raise RuntimeError("中文维基没有收录这个地名")
        return result[0], result[1], SOURCE_LABELS[SOURCE_WIKI]

    if source.startswith(SOURCE_CUSTOM_PREFIX):
        name = source[len(SOURCE_CUSTOM_PREFIX):]
        entry = next((item for item in (custom_sources or []) if item.get("name") == name), None)
        if entry is None:
            raise RuntimeError(f"找不到自定义源「{name}」，可能已被删除")
        result = custom(place, entry.get("url", ""))
        if not result:
            raise RuntimeError(f"自定义源「{name}」没有查到")
        return result[0], result[1], name

    # OpenStreetMap：主源 + 兜底
    errors = []
    for name, func_name in FALLBACK_CHAIN:
        func = globals().get(func_name)
        try:
            result = func(place) if func else None
            if result:
                return result[0], result[1], name
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    raise RuntimeError("没查到坐标。\n" + "\n".join(errors or ["所有来源都没有结果"]))
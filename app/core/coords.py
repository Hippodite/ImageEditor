"""坐标解析与坐标系纠偏。

三种坐标系：

* ``WGS84`` —— GPS 原生、国际通用。EXIF 里必须写这个，相册软件才认。
* ``GCJ02`` —— 高德 / 腾讯 / 谷歌中国用的"火星坐标"，在中国大陆偏移 300~700 米。
* ``BD09`` —— 百度在 GCJ02 之上又偏了一次。

用户从国内地图 App 复制出来的坐标，要么是 GCJ02，要么是 BD09，写进照片前
必须纠正回 WGS84，否则在别的相册里会定位到隔壁街区。

本模块只做纯计算，不依赖任何 UI 或第三方库（除了标准库），方便单独测试。
"""

from __future__ import annotations

import math
import re

WGS84 = "wgs84"
GCJ02 = "gcj02"
BD09 = "bd09"

SYSTEM_LABELS = {
    WGS84: "WGS-84（GPS）",
    GCJ02: "高德 / 腾讯",
    BD09: "百度",
}

_A = 6378245.0  # 克拉索夫斯基椭球长半轴
_EE = 0.00669342162296594323
_X_PI = math.pi * 3000.0 / 180.0


# --------------------------------------------------------------------------
# 解析：十进制 / 度分秒 / 带方向字母，全部接受
# --------------------------------------------------------------------------

_QUOTE_FIX = {
    "′": "'",
    "’": "'",
    "‘": "'",
    "″": '"',
    "”": '"',
    "“": '"',
    "º": "°",
    "　": " ",
}


def parse_coord(text: str) -> float:
    """把用户输入的坐标解析成十进制度。

    支持这些写法（大小写、全角标点、正负号混写都行）：
    ``27.94757``、``-116.3581``、``27°56'51.2"N``、``N27 56 51.2``、
    ``116°21'29"E``、``27 56.85``、``S 33°51'``。
    """
    raw = (text or "").strip()
    for bad, good in _QUOTE_FIX.items():
        raw = raw.replace(bad, good)
    raw = raw.replace(",", " ").replace("，", " ")
    if not raw:
        raise ValueError("坐标为空")

    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw):
        return float(raw)

    negative = False
    upper = raw.upper()
    # 方向字母可能在前也可能在后
    head = re.match(r"^\s*([NSEW])\s*", upper)
    tail = re.search(r"\s*([NSEW])\s*$", upper)
    if tail and tail.group(1) in ("S", "W"):
        negative = True
    if head and head.group(1) in ("S", "W"):
        negative = True
    if upper.lstrip().startswith("-"):
        negative = True

    numbers = re.findall(r"\d+(?:\.\d+)?", upper)
    if not numbers:
        raise ValueError(f"无法解析坐标：{text}")

    degree = float(numbers[0])
    minute = float(numbers[1]) if len(numbers) > 1 else 0.0
    second = float(numbers[2]) if len(numbers) > 2 else 0.0
    if minute >= 60 or second >= 60:
        raise ValueError(f"分或秒超出 0~60：{text}")

    value = abs(degree) + minute / 60.0 + second / 3600.0
    return -value if negative else value


def format_decimal(value: float, digits: int = 6) -> str:
    return f"{value:.{digits}f}"


def to_dms_text(value: float, is_latitude: bool) -> str:
    """输出成人看的度分秒，例如 ``27°56′51.2″N``。"""
    letter = ("N" if value >= 0 else "S") if is_latitude else ("E" if value >= 0 else "W")
    val = abs(value)
    degree = int(val)
    rest = (val - degree) * 60.0
    minute = int(rest)
    second = (rest - minute) * 60.0
    return f"{degree}°{minute:02d}′{second:04.1f}″{letter}"


def to_dms_rational(value: float):
    """EXIF 用的 (度,1) (分,1) (秒×10000,10000) 三元组。"""
    val = abs(value)
    degree = int(val)
    rest = (val - degree) * 60.0
    minute = int(rest)
    second = (rest - minute) * 60.0
    return ((degree, 1), (minute, 1), (int(round(second * 10000)), 10000))


# --------------------------------------------------------------------------
# GCJ02 / BD09 纠偏
# --------------------------------------------------------------------------

def out_of_china(lat: float, lon: float) -> bool:
    return not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _delta(lat: float, lon: float):
    d_lat = -100.0 + 2.0 * lon + 3.0 * lat + 0.2 * lat * lat + 0.1 * lon * lat
    d_lat += 0.2 * math.sqrt(abs(lon))
    d_lat += (20.0 * math.sin(6.0 * lon * math.pi) + 20.0 * math.sin(2.0 * lon * math.pi)) * 2.0 / 3.0
    d_lat += (20.0 * math.sin(lat * math.pi) + 40.0 * math.sin(lat / 3.0 * math.pi)) * 2.0 / 3.0
    d_lat += (160.0 * math.sin(lat / 12.0 * math.pi) + 320 * math.sin(lat * math.pi / 30.0)) * 2.0 / 3.0

    d_lon = 300.0 + lon + 2.0 * lat + 0.1 * lon * lon + 0.1 * lon * lat
    d_lon += 0.1 * math.sqrt(abs(lon))
    d_lon += (20.0 * math.sin(6.0 * lon * math.pi) + 20.0 * math.sin(2.0 * lon * math.pi)) * 2.0 / 3.0
    d_lon += (20.0 * math.sin(lon * math.pi) + 40.0 * math.sin(lon / 3.0 * math.pi)) * 2.0 / 3.0
    d_lon += (150.0 * math.sin(lon / 12.0 * math.pi) + 300.0 * math.sin(lon / 30.0 * math.pi)) * 2.0 / 3.0

    rad_lat = lat / 180.0 * math.pi
    magic = 1 - _EE * math.sin(rad_lat) ** 2
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((_A * (1 - _EE)) / (magic * sqrt_magic) * math.pi)
    d_lon = (d_lon * 180.0) / (_A / sqrt_magic * math.cos(rad_lat) * math.pi)
    return d_lat, d_lon


def wgs84_to_gcj02(lat: float, lon: float):
    if out_of_china(lat, lon):
        return lat, lon
    d_lat, d_lon = _delta(lat, lon)
    return lat + d_lat, lon + d_lon


def gcj02_to_wgs84(lat: float, lon: float):
    """迭代反解，误差 < 0.5 米。"""
    if out_of_china(lat, lon):
        return lat, lon
    w_lat, w_lon = lat, lon
    for _ in range(30):
        g_lat, g_lon = wgs84_to_gcj02(w_lat, w_lon)
        d_lat, d_lon = lat - g_lat, lon - g_lon
        w_lat += d_lat
        w_lon += d_lon
        if abs(d_lat) < 1e-10 and abs(d_lon) < 1e-10:
            break
    return w_lat, w_lon


def gcj02_to_bd09(lat: float, lon: float):
    z = math.sqrt(lon * lon + lat * lat) + 0.00002 * math.sin(lat * _X_PI)
    theta = math.atan2(lat, lon) + 0.000003 * math.cos(lon * _X_PI)
    return z * math.sin(theta) + 0.006, z * math.cos(theta) + 0.0065


def bd09_to_gcj02(lat: float, lon: float):
    x, y = lon - 0.0065, lat - 0.006
    z = math.sqrt(x * x + y * y) - 0.00002 * math.sin(y * _X_PI)
    theta = math.atan2(y, x) - 0.000003 * math.cos(x * _X_PI)
    return z * math.sin(theta), z * math.cos(theta)


def to_wgs84(lat: float, lon: float, system: str):
    """把任意支持坐标系的点纠正到 WGS84，返回 ``(lat, lon)``。"""
    if system == GCJ02:
        return gcj02_to_wgs84(lat, lon)
    if system == BD09:
        g_lat, g_lon = bd09_to_gcj02(lat, lon)
        return gcj02_to_wgs84(g_lat, g_lon)
    return lat, lon


def validate(lat: float, lon: float):
    if not -90.0 <= lat <= 90.0:
        raise ValueError("纬度必须在 -90 ~ 90 之间（南纬为负）")
    if not -180.0 <= lon <= 180.0:
        raise ValueError("经度必须在 -180 ~ 180 之间（西经为负）")
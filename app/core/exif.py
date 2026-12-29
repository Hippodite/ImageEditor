"""EXIF 读写：读取图片已有信息、写入 GPS、写入拍摄时间。

只处理 JPEG（含 MPO）。格式转换在 :mod:`app.core.imagefile` 里做，
那边会保证送到这里的文件一定是真正的 JPEG。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import piexif
from PIL import Image

from . import coords


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------

@dataclass
class GpsPoint:
    lat: float
    lon: float
    datum: str = "WGS-84"

    def as_text(self) -> str:
        return f"{self.lat:.6f}, {self.lon:.6f}"

    def as_dms(self) -> str:
        return f"{coords.to_dms_text(self.lat, True)}  {coords.to_dms_text(self.lon, False)}"


@dataclass
class ImageInfo:
    path: Path
    format: str = "?"
    width: int = 0
    height: int = 0
    mode: str = ""
    camera: str = ""
    lens: str = ""
    taken_at: str = ""          # DateTimeOriginal，原样字符串
    digitized_at: str = ""      # DateTimeDigitized
    tag_datetime: str = ""      # IFD0 DateTime
    gps: Optional[GpsPoint] = None
    file_mtime: str = ""
    error: str = ""

    @property
    def is_jpeg(self) -> bool:
        return self.format in ("JPEG", "MPO")

    @property
    def megapixels(self) -> float:
        return self.width * self.height / 1_000_000 if self.width and self.height else 0.0

    @property
    def size_text(self) -> str:
        return f"{self.width} × {self.height}" if self.width else "未知"

    @property
    def best_datetime(self) -> str:
        return self.taken_at or self.digitized_at or self.tag_datetime or self.file_mtime


_EMPTY = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None, "Interop": {}}


# --------------------------------------------------------------------------
# 读取
# --------------------------------------------------------------------------

def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "ignore").strip("\x00 ").strip()
    if value is None:
        return ""
    return str(value).strip()


def _load_exif(path: Path) -> dict:
    try:
        data = piexif.load(str(path))
        if isinstance(data, dict):
            for key in ("0th", "Exif", "GPS", "1st"):
                data.setdefault(key, {})
            data.setdefault("thumbnail", None)
            _drop_broken_thumbnail(data)
            return data
    except Exception:
        pass
    return {k: (dict(v) if isinstance(v, dict) else v) for k, v in _EMPTY.items()}


def _drop_broken_thumbnail(exif: dict) -> None:
    """扔掉坏掉的缩略图。

    很多相机照片的 EXIF 里 IFD1（缩略图）是空的或残缺的，
    piexif 在重新 dump 时会拿它当 JPEG 解析，直接报 "Given data isn't JPEG"，
    导致明明能读的照片写不进去。这里只在缩略图确实是 JPEG 时保留它。
    """
    thumb = exif.get("thumbnail")
    if thumb and isinstance(thumb, (bytes, bytearray)) and thumb[0:2] == b"\xff\xd8":
        return
    exif.pop("thumbnail", None)
    first = exif.get("1st")
    if isinstance(first, dict):
        first.pop(piexif.ImageIFD.JPEGInterchangeFormat, None)
        first.pop(piexif.ImageIFD.JPEGInterchangeFormatLength, None)


def _rational_to_float(value) -> float:
    try:
        if isinstance(value, tuple) and len(value) == 2:
            num, den = value
            return float(num) / float(den) if den else 0.0
        return float(value)
    except Exception:
        return 0.0


def _dms_to_float(dms) -> float:
    if not dms:
        return 0.0
    parts = [_rational_to_float(x) for x in dms]
    while len(parts) < 3:
        parts.append(0.0)
    return parts[0] + parts[1] / 60.0 + parts[2] / 3600.0


def read_gps(exif: dict) -> Optional[GpsPoint]:
    gps = exif.get("GPS") or {}
    if not gps:
        return None
    lat_raw = gps.get(piexif.GPSIFD.GPSLatitude)
    lon_raw = gps.get(piexif.GPSIFD.GPSLongitude)
    if not lat_raw or not lon_raw:
        return None
    lat = _dms_to_float(lat_raw)
    lon = _dms_to_float(lon_raw)
    lat_ref = _text(gps.get(piexif.GPSIFD.GPSLatitudeRef)).upper() or "N"
    lon_ref = _text(gps.get(piexif.GPSIFD.GPSLongitudeRef)).upper() or "E"
    if lat_ref.startswith("S"):
        lat = -lat
    if lon_ref.startswith("W"):
        lon = -lon
    datum = _text(gps.get(piexif.GPSIFD.GPSMapDatum)) or "WGS-84"
    if lat == 0.0 and lon == 0.0:
        return None
    return GpsPoint(lat=lat, lon=lon, datum=datum)


def read_info(path: Path) -> ImageInfo:
    """一次性读出格式、尺寸、相机、时间、坐标。任何一项读不到都留空，不抛异常。"""
    path = Path(path)
    info = ImageInfo(path=path)
    try:
        info.file_mtime = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass

    try:
        with Image.open(path) as img:
            info.format = img.format or path.suffix.lstrip(".").upper()
            info.width, info.height = img.size
            info.mode = img.mode
    except Exception as exc:  # 打不开的图片也要能显示一行原因
        info.error = f"无法读取图片：{exc}"
        info.format = path.suffix.lstrip(".").upper()
        return info

    exif = _load_exif(path)
    zeroth, exif_ifd = exif.get("0th", {}), exif.get("Exif", {})

    # 竖拍照片在文件里是横着存的，用 Orientation 换算出屏幕上的宽高
    try:
        orientation = int(zeroth.get(piexif.ImageIFD.Orientation, 1))
    except Exception:
        orientation = 1
    if orientation in (5, 6, 7, 8):
        info.width, info.height = info.height, info.width

    make = _text(zeroth.get(piexif.ImageIFD.Make))
    model = _text(zeroth.get(piexif.ImageIFD.Model))
    brand = make.split()[0] if make else ""
    if model and brand and brand.lower() in model.lower():
        camera = model                      # "NIKON CORPORATION" + "NIKON D3" 只留一次
    else:
        camera = f"{make} {model}".strip()
    info.camera = camera
    info.lens = _text(exif_ifd.get(piexif.ExifIFD.LensModel))
    info.taken_at = _text(exif_ifd.get(piexif.ExifIFD.DateTimeOriginal))
    info.digitized_at = _text(exif_ifd.get(piexif.ExifIFD.DateTimeDigitized))
    info.tag_datetime = _text(zeroth.get(piexif.ImageIFD.DateTime))
    info.gps = read_gps(exif)
    return info


def pretty_stamp(text: str) -> str:
    """把 EXIF 的 ``2016:03:22 16:50:12`` 显示成 ``2016-03-22 16:50:12``。"""
    text = (text or "").strip()
    try:
        return datetime.strptime(text, "%Y:%m:%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return text


def read_datetime_tags(path: Path) -> dict:
    """返回三类时间标签的原样字符串，用于日期页面展示。"""
    info = read_info(Path(path))
    return {
        "original": info.taken_at,
        "digitized": info.digitized_at,
        "ifd0": info.tag_datetime,
        "file": info.file_mtime,
    }


# --------------------------------------------------------------------------
# 写入
# --------------------------------------------------------------------------

def write_gps(path: Path, lat: float, lon: float) -> None:
    """把 WGS84 坐标写进 JPEG 的 GPS IFD，保留原有其它 EXIF。"""
    coords.validate(lat, lon)
    path = Path(path)
    exif = _load_exif(path)

    lat_ref = b"N" if lat >= 0 else b"S"
    lon_ref = b"E" if lon >= 0 else b"W"

    gps = exif.setdefault("GPS", {})
    gps[piexif.GPSIFD.GPSVersionID] = (2, 3, 0, 0)
    gps[piexif.GPSIFD.GPSMapDatum] = b"WGS-84"
    gps[piexif.GPSIFD.GPSLatitudeRef] = lat_ref
    gps[piexif.GPSIFD.GPSLatitude] = coords.to_dms_rational(lat)
    gps[piexif.GPSIFD.GPSLongitudeRef] = lon_ref
    gps[piexif.GPSIFD.GPSLongitude] = coords.to_dms_rational(lon)
    # 有些国产相册会读 GPSStatus / GPSProcessingMethod，补上更稳
    gps.setdefault(piexif.GPSIFD.GPSStatus, b"A")
    gps.setdefault(piexif.GPSIFD.GPSProcessingMethod, "WGS-84".encode("ascii") + b"\x00")

    piexif.insert(piexif.dump(exif), str(path))


def write_datetime(path: Path, moment: datetime, sync_file_time: bool = True) -> None:
    """把拍摄时间写进 EXIF（原始/数字化/IFD0 三处），并可同步文件修改时间。"""
    path = Path(path)
    exif = _load_exif(path)
    stamp = moment.strftime("%Y:%m:%d %H:%M:%S").encode("ascii")

    exif.setdefault("0th", {})[piexif.ImageIFD.DateTime] = stamp
    exif_ifd = exif.setdefault("Exif", {})
    exif_ifd[piexif.ExifIFD.DateTimeOriginal] = stamp
    exif_ifd[piexif.ExifIFD.DateTimeDigitized] = stamp

    offset = moment.strftime("%z")
    if offset:
        offset_bytes = offset.encode("ascii")[:6]
        for name in ("OffsetTime", "OffsetTimeOriginal", "OffsetTimeDigitized"):
            tag = getattr(piexif.ExifIFD, name, None)
            if tag is not None:
                exif_ifd[tag] = offset_bytes

    piexif.insert(piexif.dump(exif), str(path))

    if sync_file_time:
        try:
            stamp_ts = moment.timestamp()
            os.utime(path, (stamp_ts, stamp_ts))
        except Exception:
            pass
"""裁剪：按像素框裁一张副本，保留 EXIF / ICC，并把旋转摆正。"""

from __future__ import annotations

import shutil
from pathlib import Path

import piexif
from PIL import Image, ImageOps

from . import imagefile


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalize_box(box, width: int, height: int):
    """把拖出来的框整成图片范围内的整数像素框，至少 8×8。"""
    x, y, w, h = box
    w = max(8.0, min(float(w), width))
    h = max(8.0, min(float(h), height))
    x = _clamp(float(x), 0, width - w)
    y = _clamp(float(y), 0, height - h)
    return int(round(x)), int(round(y)), int(round(w)), int(round(h))


def _strip_orientation(exif_bytes: bytes) -> bytes:
    """像素已经摆正了，Orientation 必须清掉，否则相册会再转一次。"""
    if not exif_bytes:
        return b""
    try:
        data = piexif.load(exif_bytes)
        data.get("0th", {}).pop(piexif.ImageIFD.Orientation, None)
        data.get("1st", {}).pop(piexif.ImageIFD.Orientation, None)
        return piexif.dump(data)
    except Exception:
        return b""


def crop_copy(source: Path, box, out_path: Path, quality: int = 95):
    """从 ``source`` 裁出 ``box``（已摆正的像素坐标）保存到 ``out_path``，返回 (宽, 高)。"""
    source = Path(source)
    work = source
    temporary = None

    if not imagefile.is_jpeg(source):
        temporary = imagefile.prepare(source)
        work = temporary.work

    try:
        with Image.open(work) as img:
            img.load()
            exif_bytes = img.info.get("exif") or b""
            icc = img.info.get("icc_profile")
            upright = ImageOps.exif_transpose(img)
            width, height = upright.size
            left, top, crop_w, crop_h = normalize_box(box, width, height)
            cropped = upright.crop((left, top, left + crop_w, top + crop_h))

            kwargs = dict(format="JPEG", quality=quality, subsampling=0, optimize=True)
            cleaned = _strip_orientation(exif_bytes)
            if cleaned:
                kwargs["exif"] = cleaned
            if icc:
                kwargs["icc_profile"] = icc

            out_path = Path(out_path)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            cropped.save(out_path, **kwargs)
        return crop_w, crop_h
    finally:
        if temporary is not None:
            imagefile.cleanup(temporary)


def copy_to(source: Path, out_path: Path) -> Path:
    shutil.copy2(source, out_path)
    return out_path


def crop_result_name(source_name: str, width: int, height: int) -> str:
    stem = Path(source_name).stem
    return f"{stem}_crop_{width}x{height}.jpg"
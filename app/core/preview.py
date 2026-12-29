"""把本地图片变成能直接喂给 ``ft.Image`` 的 data URI。

安卓端不能可靠地按路径加载任意文件，走 base64 最稳；
同时把预览缩到 1400px 以内，避免大图拖慢界面。
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageOps


def data_uri(path: Path, max_side: int = 1400, quality: int = 85) -> str:
    with Image.open(path) as img:
        img.load()
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=quality, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def thumbnail_uri(path: Path, side: int = 160, quality: int = 80) -> str:
    return data_uri(path, max_side=side, quality=quality)


def image_size(path: Path):
    with Image.open(path) as img:
        return img.size


def display_size(path: Path):
    """摆正之后的宽高（手机竖拍的照片在文件里其实是横的）。"""
    with Image.open(path) as img:
        width, height = img.size
        try:
            orientation = img.getexif().get(274, 1)
        except Exception:
            orientation = 1
    if orientation in (5, 6, 7, 8):
        return height, width
    return width, height
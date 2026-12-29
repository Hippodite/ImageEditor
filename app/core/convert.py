"""图片格式转换：JPEG / PNG / WEBP / TIFF / BMP / ICO，默认 100% 无损、不缩放不变形。

各格式怎么保证无损：

* PNG / TIFF（Deflate）/ BMP：本身无损；
* WEBP：默认 ``lossless=True``；
* JPEG：``quality=100`` + ``subsampling=0``（4:4:4 不色度抽样），已经是 JPEG 的文件直接原样复制，零重编码；
* ICO：图标必须是正方形，居中裁方后生成 16~256 共 7 个尺寸。

透明通道：JPEG / BMP 不支持，铺白底；PNG / WEBP / TIFF / ICO 保留透明。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageOps

from . import imagefile
from .cropimage import _strip_orientation

TARGET_ORDER = ("JPEG", "PNG", "WEBP", "TIFF", "BMP", "ICO")

TARGETS: dict[str, dict] = {
    "JPEG": {"label": "JPEG", "ext": ".jpg", "lossless": False,
             "note": "质量 100 · 4:4:4 不抽样 · 透明铺白底 · 已是 JPEG 则原样复制"},
    "PNG": {"label": "PNG", "ext": ".png", "lossless": True,
            "note": "无损压缩 · 保留透明"},
    "WEBP": {"label": "WEBP", "ext": ".webp", "lossless": True,
             "note": "无损模式（lossless）· 保留透明 · 体积小"},
    "TIFF": {"label": "TIFF", "ext": ".tiff", "lossless": True,
             "note": "Deflate 无损压缩 · 保留透明 · 印刷常用"},
    "BMP": {"label": "BMP", "ext": ".bmp", "lossless": True,
            "note": "无压缩无损 · 文件较大 · 不保留透明"},
    "ICO": {"label": "ICO", "ext": ".ico", "lossless": True,
            "note": "图标：居中裁成正方形，内置 16/32/48/64/128/256 六档"},
}

ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def human_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / 1048576:.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes} B"


def to_square(img: Image.Image) -> Image.Image:
    """居中裁成正方形（不拉伸）。"""
    width, height = img.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return img.crop((left, top, left + side, top + side))


def _flatten(img: Image.Image, bg=(255, 255, 255)) -> Image.Image:
    """透明图铺到白底上（JPEG / BMP 用）。"""
    if img.mode == "P":
        img = img.convert("RGBA")
    if img.mode in ("RGBA", "LA"):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, bg)
        canvas.paste(rgba, mask=rgba.split()[-1])
        return canvas
    return img.convert("RGB")


def save_image(img: Image.Image, target: str, out_path: Path, *, quality: int = 100,
               exif_bytes: bytes = b"", icc: bytes | None = None) -> Path:
    """把一个已经摆正、已经选好目标的 PIL 图片按 ``target`` 格式写到 ``out_path``。"""
    target = target.upper()
    if target not in TARGETS:
        raise ValueError(f"不支持的格式：{target}")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cleaned_exif = _strip_orientation(exif_bytes) if exif_bytes else b""

    if target == "JPEG":
        img = _flatten(img)
        kwargs = dict(format="JPEG", quality=100, subsampling=0, optimize=True)
        if cleaned_exif:
            kwargs["exif"] = cleaned_exif
        if icc:
            kwargs["icc_profile"] = icc
        img.save(out_path, **kwargs)
    elif target == "PNG":
        if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            img = img.convert("RGBA")
        kwargs = dict(format="PNG", optimize=True)
        if icc:
            kwargs["icc_profile"] = icc
        img.save(out_path, **kwargs)
    elif target == "WEBP":
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
        kwargs = dict(format="WEBP", lossless=True, quality=100, method=4)
        if cleaned_exif:
            kwargs["exif"] = cleaned_exif
        if icc:
            kwargs["icc_profile"] = icc
        img.save(out_path, **kwargs)
    elif target == "TIFF":
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
        kwargs = dict(format="TIFF", compression="tiff_adobe_deflate")
        if icc:
            kwargs["icc_profile"] = icc
        img.save(out_path, **kwargs)
    elif target == "BMP":
        _flatten(img).save(out_path, format="BMP")
    elif target == "ICO":
        square = to_square(img)
        if square.mode != "RGBA":
            square = square.convert("RGBA")
        # 统一缩到 256×256 再保存：Pillow 只会生成"不大于源图"的尺寸，
        # 源图小于 256 时会缺最大档，所以这里总是放大/缩小到 256。
        square = square.resize((256, 256), Image.LANCZOS)
        square.save(out_path, format="ICO", sizes=ICO_SIZES)
    return out_path


def convert_copy(source: Path, target: str, out_path: Path, *, quality: int = 100) -> tuple[Path, int]:
    """把 ``source`` 转成 ``target`` 写到 ``out_path``，返回 ``(out_path, 字节数)``。"""
    source = Path(source)
    target = target.upper()
    if target not in TARGETS:
        raise ValueError(f"不支持的格式：{target}")
    out_path = Path(out_path)

    with Image.open(source) as img:
        img.load()
        source_format = (img.format or "").upper()
        exif_bytes = img.info.get("exif") or b""
        icc = img.info.get("icc_profile")

        # JPEG → JPEG：原样复制，零重编码，100% 保留原始像素
        if target == "JPEG" and source_format in imagefile.JPEG_FORMATS:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, out_path)
            return out_path, out_path.stat().st_size

        upright = ImageOps.exif_transpose(img)
        save_image(upright, target, out_path, quality=quality, exif_bytes=exif_bytes, icc=icc)
    return out_path, out_path.stat().st_size


def result_name(source_name: str, target: str) -> str:
    stem = Path(source_name).stem
    return f"{stem}{TARGETS[target.upper()]['ext']}"
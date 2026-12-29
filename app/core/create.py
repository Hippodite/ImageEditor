"""图片创作：生成证件照和图标。

* 证件照：按标准毫米尺寸（300dpi 对应的像素）裁切缩放；如果图片带透明背景
  （例如先用「AI 修图 → 一键抠图」得到的结果）会自动铺上所选底色并按人像构图；
  传入 ``cutout`` 回调时会先自动抠图再铺底色，真正做到"自动换底色"。
* 图标：居中裁成正方形，同时输出 512×512 PNG 和多尺寸 ICO（16~256）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageOps

from . import convert
from .cropimage import _strip_orientation
from .imagefile import unique_path

#: 证件照规格：像素按 300dpi、1 英寸 = 25.4mm 换算
ID_SPECS: dict[str, dict] = {
    "1inch": {"label": "一寸", "px": (295, 413), "mm": "25 × 35 mm"},
    "small1": {"label": "小一寸", "px": (260, 378), "mm": "22 × 32 mm"},
    "big1": {"label": "大一寸", "px": (390, 567), "mm": "33 × 48 mm"},
    "2inch": {"label": "二寸", "px": (413, 579), "mm": "35 × 49 mm"},
    "small2": {"label": "小二寸", "px": (413, 531), "mm": "35 × 45 mm"},
}
ID_ORDER = ("1inch", "small1", "big1", "2inch", "small2")

BG_COLORS: dict[str, tuple[str, tuple[int, int, int]]] = {
    "white": ("白底", (255, 255, 255)),
    "blue": ("蓝底", (67, 142, 219)),
    "red": ("红底", (215, 0, 27)),
    "gray": ("灰底", (217, 217, 217)),
}
BG_ORDER = ("white", "blue", "red", "gray")

ICON_PNG_SIZE = 512
ICON_ICO_SIZE = 256


def has_alpha(img: Image.Image) -> bool:
    """图片是否真的带透明区域（全不透明的 RGBA 不算）。"""
    if img.mode == "P":
        if "transparency" not in img.info:
            return False
        img = img.convert("RGBA")
    if img.mode not in ("RGBA", "LA"):
        return False
    alpha = img.convert("RGBA").split()[-1]
    low, _high = alpha.getextrema()
    return low < 250


def _crop_to_ratio(img: Image.Image, ratio: float) -> Image.Image:
    width, height = img.size
    current = width / height
    if abs(current - ratio) < 1e-4:
        return img
    if current > ratio:          # 太宽：裁两边
        new_w = int(round(height * ratio))
        left = (width - new_w) // 2
        return img.crop((left, 0, left + new_w, height))
    new_h = int(round(width / ratio))   # 太高：裁上下（略偏上，保住头部）
    top = int(round((height - new_h) * 0.35))
    return img.crop((0, top, width, top + new_h))


def _compose_on_background(rgba: Image.Image, size: tuple[int, int],
                           bg: tuple[int, int, int]) -> Optional[Image.Image]:
    """把人像（带透明通道）按证件照构图放到纯色底上，返回 RGB；找不到人像返回 None。"""
    width, height = size
    alpha = rgba.split()[-1]
    bbox = alpha.point(lambda value: 255 if value > 40 else 0).getbbox()
    if not bbox:
        return None
    left, top, right, bottom = bbox
    subject = rgba.crop(bbox)
    sub_w, sub_h = subject.size
    scale = min((width * 0.98) / sub_w, (height * 0.88) / sub_h)
    out_w = max(1, int(round(sub_w * scale)))
    out_h = max(1, int(round(sub_h * scale)))
    resized = subject.resize((out_w, out_h), Image.LANCZOS)
    canvas = Image.new("RGB", (width, height), bg)
    x = (width - out_w) // 2
    y = int(round(height * 0.06))
    if y + out_h > height:
        y = max(0, height - out_h)
    canvas.paste(resized, (x, y), resized)
    return canvas


def make_id_photo(source: Path, spec_key: str, bg_key: str, out_path: Path, *,
                  cutout: Optional[Callable[[Image.Image], Image.Image]] = None,
                  quality: int = 95) -> tuple[Path, int, int]:
    """生成证件照，返回 ``(out_path, 宽, 高)``。

    ``cutout`` 不为空时先把人抠出来再铺底色（AI 换底色）；否则只在图片本身
    带透明通道时才会铺底色。
    """
    if spec_key not in ID_SPECS:
        raise ValueError(f"未知的证件照规格：{spec_key}")
    if bg_key not in BG_COLORS:
        raise ValueError(f"未知的底色：{bg_key}")
    width, height = ID_SPECS[spec_key]["px"]
    bg = BG_COLORS[bg_key][1]

    source = Path(source)
    out_path = Path(out_path)
    with Image.open(source) as img:
        img.load()
        exif_bytes = img.info.get("exif") or b""
        icc = img.info.get("icc_profile")
        upright = ImageOps.exif_transpose(img)
        source_format = (img.format or "").upper()

        rgba: Optional[Image.Image] = None
        if cutout is not None:
            rgba = cutout(upright.convert("RGB")).convert("RGBA")
        elif has_alpha(upright):
            rgba = upright.convert("RGBA")

        result: Optional[Image.Image] = None
        if rgba is not None and has_alpha(rgba):
            result = _compose_on_background(rgba, (width, height), bg)

        if result is None:
            # 普通照片：按比例裁切后缩放到标准像素
            result = _crop_to_ratio(upright.convert("RGB"), width / height)
            result = result.resize((width, height), Image.LANCZOS)

    kwargs = dict(format="JPEG", quality=quality, subsampling=0, optimize=True,
                  dpi=(300, 300))
    cleaned = _strip_orientation(exif_bytes) if source_format in ("JPEG", "MPO", "JPG") else b""
    if cleaned:
        kwargs["exif"] = cleaned
    if icc:
        kwargs["icc_profile"] = icc
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(out_path, **kwargs)
    return out_path, width, height


def id_photo_name(source_name: str, spec_key: str, bg_key: str) -> str:
    return f"{Path(source_name).stem}_idphoto_{spec_key}_{bg_key}.jpg"


def make_icon(source: Path, out_dir: Path, *, png_size: int = ICON_PNG_SIZE) -> tuple[Path, Path]:
    """居中裁方后生成 ``xxx_icon.png``（512）与 ``xxx_icon.ico``（多尺寸），返回两个路径。"""
    source = Path(source)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as img:
        img.load()
        upright = ImageOps.exif_transpose(img)
        if upright.mode == "P":
            upright = upright.convert("RGBA")
        if upright.mode not in ("RGB", "RGBA"):
            upright = upright.convert("RGBA" if has_alpha(upright) else "RGB")
        square = convert.to_square(upright)

    png_path = unique_path(out_dir, f"{source.stem}_icon.png")
    png_img = square.resize((png_size, png_size), Image.LANCZOS)
    png_img.save(png_path, format="PNG", optimize=True)

    ico_path = unique_path(out_dir, f"{source.stem}_icon.ico")
    ico_source = square.convert("RGBA").resize((ICON_ICO_SIZE, ICON_ICO_SIZE), Image.LANCZOS)
    ico_source.save(ico_path, format="ICO", sizes=convert.ICO_SIZES)
    return png_path, ico_path
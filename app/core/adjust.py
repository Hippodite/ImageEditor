"""调色 / 滤镜：曝光、亮度、对比度、饱和度、色温、锐化，以及几套一键预设。

全部基于 Pillow（``ImageEnhance`` + 逐通道查找表），不依赖 numpy，
所以手机版也能用。参数语义参考 Lightroom / OpenPixels 的常用滑块：

* ``exposure``    曝光，单位 EV（-1.5 ~ +1.5），线性倍率 ``2^EV``
* ``brightness``  亮度微调（-0.3 ~ +0.3）
* ``contrast``    对比度（-0.5 ~ +0.5）
* ``saturation``  饱和度（-1 全灰 ~ +1 加倍）
* ``temperature`` 色温（-1 冷 ~ +1 暖），红/蓝通道反向偏移
* ``sharpen``     锐化（0 ~ 1），映射到 ImageEnhance.Sharpness
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

from .cropimage import _strip_orientation

DEFAULTS: dict[str, float] = {
    "exposure": 0.0,
    "brightness": 0.0,
    "contrast": 0.0,
    "saturation": 0.0,
    "temperature": 0.0,
    "sharpen": 0.0,
}

#: 预设：id -> (中文名, 参数)。"original" 全部归零。
PRESETS: dict[str, tuple[str, dict[str, float]]] = {
    "original": ("原图", dict(DEFAULTS)),
    "bright": ("明亮", {"exposure": 0.25, "brightness": 0.04, "contrast": 0.06,
                       "saturation": 0.12, "temperature": 0.05, "sharpen": 0.2}),
    "soft": ("柔和", {"exposure": 0.0, "brightness": 0.05, "contrast": -0.10,
                     "saturation": -0.08, "temperature": 0.08, "sharpen": 0.0}),
    "film": ("胶片", {"exposure": -0.05, "brightness": 0.0, "contrast": 0.12,
                     "saturation": -0.15, "temperature": 0.18, "sharpen": 0.1}),
    "cool": ("冷调", {"exposure": 0.0, "brightness": 0.0, "contrast": 0.08,
                     "saturation": 0.05, "temperature": -0.25, "sharpen": 0.15}),
    "mono": ("黑白", {"exposure": 0.0, "brightness": 0.0, "contrast": 0.10,
                     "saturation": -1.0, "temperature": 0.0, "sharpen": 0.2}),
}

#: 界面滑块：(参数名, 中文名, 最小值, 最大值, 分格数, 显示格式)
SLIDERS = (
    ("exposure", "曝光", -1.5, 1.5, 60, "{:+.2f}"),
    ("brightness", "亮度", -0.3, 0.3, 60, "{:+.2f}"),
    ("contrast", "对比度", -0.5, 0.5, 50, "{:+.2f}"),
    ("saturation", "饱和度", -1.0, 1.0, 40, "{:+.2f}"),
    ("temperature", "色温", -1.0, 1.0, 40, "{:+.2f}"),
    ("sharpen", "锐化", 0.0, 1.0, 20, "{:.2f}"),
)


def _lut(gain: float) -> list[int]:
    return [max(0, min(255, int(round(i * gain)))) for i in range(256)]


def normalize_params(params: dict | None) -> dict[str, float]:
    result = dict(DEFAULTS)
    for key, value in (params or {}).items():
        if key in result and value is not None:
            try:
                result[key] = float(value)
            except (TypeError, ValueError):
                pass
    return result


def apply_adjust(img: Image.Image, params: dict | None = None) -> Image.Image:
    """对 PIL 图片套用调色参数，返回新图（有透明通道会保留）。"""
    p = normalize_params(params)
    source = ImageOps.exif_transpose(img)
    alpha = None
    if source.mode in ("RGBA", "LA") or (source.mode == "P" and "transparency" in source.info):
        rgba = source.convert("RGBA")
        alpha = rgba.split()[-1]
        rgb = rgba.convert("RGB")
    else:
        rgb = source.convert("RGB")

    exposure = 2.0 ** p["exposure"]
    brightness = 1.0 + p["brightness"]
    temp = p["temperature"]
    base = exposure * brightness
    gain_r = base * (1.0 + 0.16 * temp)
    gain_g = base * (1.0 + 0.02 * temp)
    gain_b = base * (1.0 - 0.16 * temp)
    if abs(gain_r - 1.0) > 1e-4 or abs(gain_g - 1.0) > 1e-4 or abs(gain_b - 1.0) > 1e-4:
        rgb = rgb.point(_lut(gain_r) + _lut(gain_g) + _lut(gain_b))

    if abs(p["contrast"]) > 1e-4:
        rgb = ImageEnhance.Contrast(rgb).enhance(1.0 + p["contrast"])
    if abs(p["saturation"]) > 1e-4:
        rgb = ImageEnhance.Color(rgb).enhance(max(0.0, 1.0 + p["saturation"]))
    if p["sharpen"] > 0.01:
        rgb = ImageEnhance.Sharpness(rgb).enhance(1.0 + 2.5 * p["sharpen"])

    if alpha is not None:
        rgb = rgb.convert("RGBA")
        rgb.putalpha(alpha)
    return rgb


def apply_copy(source: Path, params: dict | None, out_path: Path, quality: int = 95) -> Path:
    """套用调色后另存 JPEG 副本（保留 EXIF / ICC，像素已摆正）。"""
    source = Path(source)
    out_path = Path(out_path)
    with Image.open(source) as img:
        img.load()
        exif_bytes = img.info.get("exif") or b""
        icc = img.info.get("icc_profile")
        result = apply_adjust(img, params)
    if result.mode == "RGBA":
        canvas = Image.new("RGB", result.size, (255, 255, 255))
        canvas.paste(result, mask=result.split()[-1])
        result = canvas
    kwargs = dict(format="JPEG", quality=quality, subsampling=0, optimize=True)
    cleaned = _strip_orientation(exif_bytes)
    if cleaned:
        kwargs["exif"] = cleaned
    if icc:
        kwargs["icc_profile"] = icc
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(out_path, **kwargs)
    return out_path


def preview_uri(source: Path, params: dict | None, max_side: int = 720, quality: int = 85) -> str:
    """调色后的预览图（data URI），界面滑块松手后调用。"""
    with Image.open(source) as img:
        img.load()
        result = apply_adjust(img, params)
    if result.mode == "RGBA":
        canvas = Image.new("RGB", result.size, (255, 255, 255))
        canvas.paste(result, mask=result.split()[-1])
        result = canvas
    if max(result.size) > max_side:
        result.thumbnail((max_side, max_side), Image.LANCZOS)
    buffer = io.BytesIO()
    result.save(buffer, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def result_name(source_name: str) -> str:
    return f"{Path(source_name).stem}_edit.jpg"
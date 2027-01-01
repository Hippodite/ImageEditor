"""调色 / 滤镜：15 项常见参数 + 一键预设。

全部基于 Pillow（``ImageEnhance``、``ImageFilter``、``ImageChops`` 与查找表），
不依赖 numpy / OpenCV，所以手机版也能用。参数语义参考 Lightroom / OpenPixels：

光效
* ``exposure``    曝光，单位 EV（-1.5 ~ +1.5），线性倍率 ``2^EV``
* ``brightness``  亮度微调（-0.3 ~ +0.3）
* ``contrast``    对比度（-0.5 ~ +0.5）
* ``highlights``  高光（-1 压暗高光 ~ +1 提亮高光）
* ``shadows``     阴影（-1 压暗暗部 ~ +1 提亮暗部）
* ``whites``      白色（-1 压暗纯白 ~ +1 提亮白色）
* ``blacks``      黑色（-1 压实黑色 ~ +1 提亮黑色）
色彩
* ``saturation``  饱和度（-1 全灰 ~ +1 加倍）
* ``vibrance``    自然饱和度（优先提亮低饱和区域，保护肤色）
* ``temperature`` 色温（-1 冷 ~ +1 暖），红/蓝通道反向偏移
* ``tint``        色调（-1 偏绿 ~ +1 偏品红），绿/红蓝通道反向偏移
细节
* ``sharpen``     锐化（0 ~ 1），映射到 ImageEnhance.Sharpness
* ``clarity``     清晰度（-1 柔化 ~ +1 局部对比 / 去灰）
* ``grain``       颗粒（0 ~ 1），叠加单色胶片颗粒
* ``vignette``    暗角（0 ~ 1），四周压暗
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

from .cropimage import _strip_orientation

DEFAULTS: dict[str, float] = {
    "exposure": 0.0,
    "brightness": 0.0,
    "contrast": 0.0,
    "highlights": 0.0,
    "shadows": 0.0,
    "whites": 0.0,
    "blacks": 0.0,
    "saturation": 0.0,
    "vibrance": 0.0,
    "temperature": 0.0,
    "tint": 0.0,
    "sharpen": 0.0,
    "clarity": 0.0,
    "grain": 0.0,
    "vignette": 0.0,
}

#: 预设：id -> (中文名, 参数)。"original" 全部归零，其余没写到的键由 normalize_params 补 0。
PRESETS: dict[str, tuple[str, dict[str, float]]] = {
    "original": ("原图", dict(DEFAULTS)),
    "bright": ("明亮", {"exposure": 0.25, "brightness": 0.04, "contrast": 0.06,
                       "shadows": 0.12, "highlights": -0.10,
                       "saturation": 0.12, "vibrance": 0.10, "temperature": 0.05,
                       "sharpen": 0.2, "clarity": 0.10}),
    "soft": ("柔和", {"exposure": 0.0, "brightness": 0.05, "contrast": -0.10,
                     "highlights": -0.08, "shadows": 0.15, "blacks": 0.08,
                     "saturation": -0.08, "temperature": 0.08, "clarity": -0.10}),
    "film": ("胶片", {"exposure": -0.05, "brightness": 0.0, "contrast": 0.12,
                     "highlights": -0.15, "shadows": 0.12,
                     "saturation": -0.15, "temperature": 0.18,
                     "sharpen": 0.1, "grain": 0.25, "vignette": 0.25}),
    "cool": ("冷调", {"exposure": 0.0, "brightness": 0.0, "contrast": 0.08,
                     "highlights": -0.05, "saturation": 0.05, "vibrance": 0.10,
                     "temperature": -0.25, "tint": -0.05, "sharpen": 0.15, "clarity": 0.10}),
    "mono": ("黑白", {"exposure": 0.0, "brightness": 0.0, "contrast": 0.10,
                     "highlights": -0.05, "shadows": 0.05, "whites": 0.08,
                     "blacks": -0.10, "saturation": -1.0, "temperature": 0.0,
                     "sharpen": 0.2, "clarity": 0.15}),
    "vivid": ("鲜艳", {"exposure": 0.05, "contrast": 0.12, "highlights": -0.12,
                      "shadows": 0.08, "saturation": 0.15, "vibrance": 0.35,
                      "sharpen": 0.2, "clarity": 0.25}),
    "vintage": ("复古", {"contrast": -0.05, "highlights": -0.20, "shadows": 0.20,
                        "blacks": 0.20, "saturation": -0.15, "vibrance": -0.05,
                        "temperature": 0.20, "tint": 0.08, "grain": 0.30,
                        "vignette": 0.35}),
}

#: 界面滑块：(参数名, 中文名, 最小值, 最大值, 分格数, 显示格式)
SLIDERS = (
    ("exposure", "曝光", -1.5, 1.5, 60, "{:+.2f}"),
    ("brightness", "亮度", -0.3, 0.3, 60, "{:+.2f}"),
    ("contrast", "对比度", -0.5, 0.5, 50, "{:+.2f}"),
    ("highlights", "高光", -1.0, 1.0, 40, "{:+.2f}"),
    ("shadows", "阴影", -1.0, 1.0, 40, "{:+.2f}"),
    ("whites", "白色", -1.0, 1.0, 40, "{:+.2f}"),
    ("blacks", "黑色", -1.0, 1.0, 40, "{:+.2f}"),
    ("saturation", "饱和度", -1.0, 1.0, 40, "{:+.2f}"),
    ("vibrance", "自然饱和度", -1.0, 1.0, 40, "{:+.2f}"),
    ("temperature", "色温", -1.0, 1.0, 40, "{:+.2f}"),
    ("tint", "色调", -1.0, 1.0, 40, "{:+.2f}"),
    ("sharpen", "锐化", 0.0, 1.0, 20, "{:.2f}"),
    ("clarity", "清晰度", -1.0, 1.0, 40, "{:+.2f}"),
    ("grain", "颗粒", 0.0, 1.0, 20, "{:.2f}"),
    ("vignette", "暗角", 0.0, 1.0, 20, "{:.2f}"),
)

#: 界面分组：id -> (分组名, 依次包含的参数)
GROUPS = (
    ("light", "光效", ("exposure", "brightness", "contrast",
                       "highlights", "shadows", "whites", "blacks")),
    ("color", "色彩", ("saturation", "vibrance", "temperature", "tint")),
    ("detail", "细节", ("sharpen", "clarity", "grain", "vignette")),
)


def _lut(gain: float) -> list[int]:
    return [max(0, min(255, int(round(i * gain)))) for i in range(256)]


def _ramp_lut(start: float, end: float, invert: bool = False) -> list[int]:
    """按亮度生成平滑权重 LUT：start 处为 0、end 处为 255（invert=True 反过来）。"""
    span = float(max(1.0, end - start))
    out: list[int] = []
    for i in range(256):
        t = max(0.0, min(1.0, (i - start) / span))
        w = t * t * (3.0 - 2.0 * t)
        if invert:
            w = 1.0 - w
        out.append(int(round(w * 255)))
    return out


#: 亮度蒙版：(蒙版 LUT, 正方向加亮系数, 负方向压暗系数)
_TONE_MASKS = {
    "highlights": (_ramp_lut(128, 255), 0.28, 0.45),
    "shadows": (_ramp_lut(0, 120, invert=True), 0.32, 0.45),
    "whites": (_ramp_lut(200, 255), 0.22, 0.35),
    "blacks": (_ramp_lut(0, 64, invert=True), 0.25, 0.55),
}


def normalize_params(params: dict | None) -> dict[str, float]:
    result = dict(DEFAULTS)
    for key, value in (params or {}).items():
        if key in result and value is not None:
            try:
                result[key] = float(value)
            except (TypeError, ValueError):
                pass
    return result


def _apply_tone(rgb: Image.Image, luminance: Image.Image, key: str, amount: float) -> Image.Image:
    """用亮度蒙版只调整对应的明暗区间（高光/阴影/白色/黑色）。"""
    if abs(amount) < 1e-3:
        return rgb
    lut, add_strength, sub_strength = _TONE_MASKS[key]
    mask = luminance.point(lut)
    if amount > 0:
        delta = mask.point(lambda v: min(255, int(round(v * amount * add_strength))))
        return ImageChops.add(rgb, delta.convert("RGB"))
    k = min(0.95, -amount * sub_strength)
    factor = mask.point(lambda v: max(0, 255 - int(round(v * k))))
    return ImageChops.multiply(rgb, factor.convert("RGB"))


def _apply_vibrance(rgb: Image.Image, amount: float) -> Image.Image:
    """自然饱和度：只动 HSV 的饱和度通道，低饱和像素受益更多。"""
    if abs(amount) < 1e-3:
        return rgb
    hsv = rgb.convert("HSV")
    hue, sat, val = hsv.split()
    if amount > 0:
        lut = [min(255, int(round(i + amount * 0.9 * i * (255 - i) / 255.0)))
               for i in range(256)]
    else:
        k = max(0.0, 1.0 + amount)
        lut = [int(round(i * k)) for i in range(256)]
    sat = sat.point(lut)
    return Image.merge("HSV", (hue, sat, val)).convert("RGB")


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

    # ---- 光效：曝光 / 亮度 / 色温 / 色调 合成一次逐通道查找表 ----
    exposure = 2.0 ** p["exposure"]
    brightness = 1.0 + p["brightness"]
    temp = p["temperature"]
    tint = p["tint"]
    base = exposure * brightness
    gain_r = base * max(0.05, 1.0 + 0.16 * temp + 0.06 * tint)
    gain_g = base * max(0.05, 1.0 + 0.02 * temp - 0.12 * tint)
    gain_b = base * max(0.05, 1.0 - 0.16 * temp + 0.06 * tint)
    if (abs(gain_r - 1.0) > 1e-4 or abs(gain_g - 1.0) > 1e-4
            or abs(gain_b - 1.0) > 1e-4):
        rgb = rgb.point(_lut(gain_r) + _lut(gain_g) + _lut(gain_b))

    if abs(p["contrast"]) > 1e-4:
        rgb = ImageEnhance.Contrast(rgb).enhance(1.0 + p["contrast"])

    # ---- 光效：高光 / 阴影 / 白色 / 黑色（亮度蒙版） ----
    tone_keys = ("highlights", "shadows", "whites", "blacks")
    if any(abs(p[key]) > 1e-3 for key in tone_keys):
        luminance = rgb.convert("L")
        for key in tone_keys:
            rgb = _apply_tone(rgb, luminance, key, p[key])

    # ---- 色彩：饱和度 / 自然饱和度 ----
    if abs(p["saturation"]) > 1e-4:
        rgb = ImageEnhance.Color(rgb).enhance(max(0.0, 1.0 + p["saturation"]))
    if abs(p["vibrance"]) > 1e-3:
        rgb = _apply_vibrance(rgb, p["vibrance"])

    # ---- 细节：锐化 / 清晰度 / 颗粒 / 暗角 ----
    if p["sharpen"] > 0.01:
        rgb = ImageEnhance.Sharpness(rgb).enhance(1.0 + 2.5 * p["sharpen"])
    if p["clarity"] > 0.01:
        rgb = rgb.filter(ImageFilter.UnsharpMask(
            radius=10, percent=int(round(120 * p["clarity"])), threshold=2))
    elif p["clarity"] < -0.01:
        blurred = rgb.filter(ImageFilter.GaussianBlur(radius=3))
        rgb = Image.blend(rgb, blurred, min(0.65, -p["clarity"] * 0.65))
    if p["grain"] > 0.01:
        sigma = 8.0 + 30.0 * p["grain"]
        noise = Image.effect_noise(rgb.size, sigma).convert("RGB")
        rgb = ImageChops.add(rgb, noise, scale=1.0, offset=-128)
    if p["vignette"] > 0.01:
        ramp = Image.radial_gradient("L").resize(rgb.size, Image.Resampling.BILINEAR)
        strength = 0.85 * p["vignette"]
        factor = ramp.point(
            lambda v: max(0, 255 - int(round(((v / 255.0) ** 1.6) * strength * 255))))
        rgb = ImageChops.multiply(rgb, factor.convert("RGB"))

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

"""文件层：判断真实编码格式、转成真正的 JPEG、备份、写回。

核心约定
--------
1. 用户给的扩展名不算数，用 Pillow 读出来的 ``format`` 才算数。
2. 非 JPEG（WebP / PNG / BMP / GIF / TIFF …）先转成真正的 JPEG，再写 EXIF。
3. 修改永远发生在临时工作副本上，最后一步才写回原图，避免半途出错把原图写坏。
4. 写回前先留一份 ``原名.orig`` 备份（只留一次，不覆盖已有备份）。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image

JPEG_FORMATS = {"JPEG", "MPO", "JPG"}
HEIF_SUFFIXES = {".heic", ".heif", ".avif"}

#: 这些路径特征说明拿到的只是系统/应用转存的临时副本，不是相册里的原文件
_APP_COPY_MARKERS = (
    "/cache/",
    "\\cache\\",
    "/data/user/",
    "/data/data/",
    "android/data",
    "/files/",
    "\\temp\\",
)


@dataclass
class Prepared:
    """一张等待修改的图片。"""

    source: Path
    work: Path
    original_format: str
    converted: bool

    @property
    def was_webp_or_other(self) -> bool:
        return self.converted


def true_format(path: Path) -> str:
    """图片的真实编码格式，读不出来返回空字符串。"""
    try:
        with Image.open(path) as img:
            return (img.format or "").upper()
    except Exception:
        return ""


def is_jpeg(path: Path) -> bool:
    return true_format(path) in JPEG_FORMATS


def work_dir() -> Path:
    folder = Path(tempfile.gettempdir()) / "imageeditor_work"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _to_jpeg(src: Path, dst: Path, quality: int = 95) -> None:
    with Image.open(src) as img:
        img.load()
        exif_bytes = img.info.get("exif") or b""
        icc = img.info.get("icc_profile")
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            canvas = Image.new("RGB", img.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.split()[-1])
            out = canvas
        else:
            out = img.convert("RGB")
        kwargs = dict(format="JPEG", quality=quality, subsampling=0, optimize=True)
        if exif_bytes:
            kwargs["exif"] = exif_bytes
        if icc:
            kwargs["icc_profile"] = icc
        out.save(dst, **kwargs)


def prepare(path: Path, folder: Optional[Path] = None) -> Prepared:
    """把图片变成"可以安全写 EXIF 的 JPEG 工作副本"。"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在：{path}")
    if path.suffix.lower() in HEIF_SUFFIXES:
        raise ValueError(f"{path.name}：HEIC/AVIF 需要额外解码器，当前版本还不支持，请先转成 JPEG")

    fmt = true_format(path)
    if not fmt:
        raise ValueError(f"{path.name}：不是可识别的图片，或文件已损坏")

    folder = folder or work_dir()
    folder.mkdir(parents=True, exist_ok=True)
    work = folder / f"{uuid.uuid4().hex[:8]}_{path.stem[:40]}.jpg"

    if fmt in JPEG_FORMATS:
        shutil.copyfile(path, work)
        try:
            shutil.copystat(path, work)
        except Exception:
            pass
        return Prepared(source=path, work=work, original_format=fmt, converted=False)

    _to_jpeg(path, work)
    return Prepared(source=path, work=work, original_format=fmt, converted=True)


def backup_once(path: Path) -> Optional[Path]:
    """在第一次覆盖前留存原图，返回备份路径（不需要或失败则 None）。"""
    path = Path(path)
    target = path.with_name(path.name + ".orig")
    if target.exists():
        return target
    try:
        shutil.copy2(path, target)
        return target
    except Exception:
        return None


def looks_like_app_copy(path: Path) -> bool:
    """安卓上系统常常只给一个缓存副本，改它等于什么都没改。"""
    text = str(path).lower()
    return any(marker in text for marker in _APP_COPY_MARKERS)


def commit(work: Path, source: Path, preserve_times: bool = True) -> None:
    """把工作副本写回原图路径。权限不足时抛 PermissionError，由上层转"另存"。"""
    source = Path(source)
    keep = None
    if preserve_times:
        try:
            keep = source.stat()
        except Exception:
            keep = None

    with open(work, "rb") as fsrc, open(source, "wb") as fdst:
        shutil.copyfileobj(fsrc, fdst, length=1024 * 512)

    if keep is not None:
        try:
            os.utime(source, ns=(keep.st_atime_ns, keep.st_mtime_ns))
        except Exception:
            pass


def unique_path(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    candidate = folder / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    index = 2
    while True:
        candidate = folder / f"{stem}-{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def save_copy(work: Path, dest_folder: Path, name: str, preserve_times: bool = True) -> Path:
    """把工作副本另存到指定目录，返回新路径。"""
    dest = unique_path(dest_folder, name)
    shutil.copy2(work, dest) if preserve_times else shutil.copyfile(work, dest)
    return dest


def cleanup(prepared: Prepared) -> None:
    try:
        prepared.work.unlink(missing_ok=True)
    except Exception:
        pass
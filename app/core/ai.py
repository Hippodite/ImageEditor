"""AI 修图：rembg 抠图（去背景）+ OpenCV 消除（修补选区）。

重依赖（rembg / onnxruntime / opencv / numpy）全部在函数里延迟导入，
导入本模块永远不会失败：安卓 APK 里没有这些依赖时
:func:`capabilities` 返回 False，界面据此把这个功能标成"仅电脑版"，而不是崩溃。

模型不再依赖 rembg 自带的 pooch 下载（GitHub Release 在国内经常只有几 KB/s），
改成自带的多线程分块下载：优先 hf-mirror.com 镜像，失败再退回 GitHub，
下完校验 MD5，放进 rembg 自己的模型目录，rembg 会直接复用。
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageOps

MODEL_NAME = "u2net"
MODEL_FILENAME = "u2net.onnx"
MODEL_MD5 = "60024c5c889badc19c04ad937298a77b"
MODEL_SIZE = 175997641
_UA = "ImageEditor/2.1"

#: 按顺序尝试的模型下载地址：国内镜像优先
MODEL_URLS = (
    "https://hf-mirror.com/tomjackson2023/rembg/resolve/main/u2net.onnx",
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx",
)

_SESSION = None
_DOWNLOAD_LOCK = threading.Lock()


# --------------------------------------------------------------------------
# 能力探测
# --------------------------------------------------------------------------

def capabilities() -> dict:
    """``{"cutout": bool, "erase": bool}``：当前环境能做哪几种 AI 修图。"""
    has_ai_stack = True
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except Exception:
        has_ai_stack = False
    if not has_ai_stack:
        return {"cutout": False, "erase": False}
    try:
        import rembg  # noqa: F401
        cutout = True
    except Exception:
        cutout = False
    return {"cutout": cutout, "erase": True}


# --------------------------------------------------------------------------
# 模型：定位 / 校验 / 下载
# --------------------------------------------------------------------------

def _model_root() -> Path:
    """和 rembg 的 ``BaseSession.rembg_home`` 保持一致。"""
    home = os.getenv("U2NET_HOME")
    if home:
        return Path(os.path.expanduser(home))
    rembg_home = os.getenv("REMBG_HOME")
    if rembg_home:
        return Path(os.path.expanduser(rembg_home))
    xdg = os.getenv("XDG_DATA_HOME")
    if xdg:
        return Path(os.path.expanduser(xdg)) / "rembg"
    return Path(os.path.expanduser("~")) / ".rembg"


def model_path() -> Path:
    # 新版 rembg 的目录结构；旧版平铺的 ~/.u2net/u2net.onnx 由 rembg 自己兜底识别
    return _model_root() / "models" / MODEL_NAME / MODEL_FILENAME


def _md5(path: Path) -> str:
    hasher = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def model_ready() -> bool:
    """模型文件在、大小和 MD5 都对（只做快速大小判断，MD5 在真正加载前校验）。"""
    target = model_path()
    try:
        if not target.exists() or target.stat().st_size != MODEL_SIZE:
            return False
    except Exception:
        return False
    return _md5(target) == MODEL_MD5


class _NoRange(Exception):
    """服务器不支持断点续传，只能整文件下载。"""


def _download_parallel(url: str, target: Path, progress: Optional[Callable[[int, int], None]],
                       workers: int = 8) -> None:
    """多线程分块下载（hf-mirror 单连接只有 ~200KB/s，8 条并行能快很多）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    part_dir = target.parent / (target.name + ".parts")
    part_dir.mkdir(parents=True, exist_ok=True)
    total = MODEL_SIZE
    chunk = (total + workers - 1) // workers
    done = [0] * workers
    errors: list[Exception] = []
    lock = threading.Lock()
    last_report = [0.0]

    def report(force: bool = False) -> None:
        if progress is None:
            return
        now = time.monotonic()
        if not force and now - last_report[0] < 0.4:
            return
        last_report[0] = now
        try:
            progress(sum(done), total)
        except Exception:
            pass

    def worker(index: int, start: int, end: int) -> None:
        part = part_dir / f"{index}.part"
        size = end - start + 1
        have = part.stat().st_size if part.exists() else 0
        if have > size:            # 上次留下的残片异常，重来
            part.unlink(missing_ok=True)
            have = 0
        done[index] = have
        attempts = 0
        while start + have <= end:
            try:
                request = urllib.request.Request(url, headers={
                    "User-Agent": _UA,
                    "Range": f"bytes={start + have}-{end}",
                })
                with urllib.request.urlopen(request, timeout=30) as response:
                    if getattr(response, "status", 200) != 206:
                        raise _NoRange()
                    with open(part, "ab") as handle:
                        while start + have <= end:
                            buf = response.read(256 * 1024)
                            if not buf:
                                break
                            handle.write(buf)
                            have += len(buf)
                            with lock:
                                done[index] = have
                                report()
                attempts = 0
                if start + have <= end:
                    # 提前断开：下一轮从文件实际大小续传
                    continue
            except _NoRange:
                errors.append(_NoRange())
                return
            except Exception as exc:  # 网络抖动：最多重试 4 次
                attempts += 1
                if attempts >= 4:
                    errors.append(exc)
                    return
                time.sleep(1.0 * attempts)
        with lock:
            report(force=True)

    threads = []
    for i in range(workers):
        start = i * chunk
        end = min(total, (i + 1) * chunk) - 1
        thread = threading.Thread(target=worker, args=(i, start, end), daemon=True)
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join()

    if errors:
        raise errors[0]

    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "wb") as out:
        for i in range(workers):
            part = part_dir / f"{i}.part"
            with open(part, "rb") as handle:
                while True:
                    buf = handle.read(1024 * 1024)
                    if not buf:
                        break
                    out.write(buf)
            part.unlink(missing_ok=True)
    os.replace(tmp, target)
    try:
        part_dir.rmdir()
    except Exception:
        pass


def _download_single(url: str, target: Path, progress: Optional[Callable[[int, int], None]]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    request = urllib.request.Request(url, headers={"User-Agent": _UA})
    received = 0
    last = 0.0
    with urllib.request.urlopen(request, timeout=30) as response, open(tmp, "wb") as handle:
        total = int(response.headers.get("Content-Length") or MODEL_SIZE)
        while True:
            buf = response.read(256 * 1024)
            if not buf:
                break
            handle.write(buf)
            received += len(buf)
            now = time.monotonic()
            if progress is not None and now - last > 0.4:
                last = now
                try:
                    progress(received, total)
                except Exception:
                    pass
    os.replace(tmp, target)


def ensure_model(progress: Optional[Callable[[int, int], None]] = None,
                 log: Optional[Callable[[str], None]] = None) -> Path:
    """保证抠图模型在本机就绪，返回模型路径。``progress(已下载, 总字节)``。"""
    with _DOWNLOAD_LOCK:
        target = model_path()
        if target.exists():
            if target.stat().st_size == MODEL_SIZE and _md5(target) == MODEL_MD5:
                return target
            try:
                target.unlink()
            except Exception:
                pass

        errors: list[str] = []
        for url in MODEL_URLS:
            try:
                if log:
                    log(f"正在下载抠图模型（约 168MB）…")
                _download_parallel(url, target, progress)
                if target.exists() and _md5(target) == MODEL_MD5:
                    return target
                errors.append(f"{url}: 校验失败")
            except _NoRange:
                try:
                    _download_single(url, target, progress)
                    if target.exists() and _md5(target) == MODEL_MD5:
                        return target
                    errors.append(f"{url}: 校验失败")
                except Exception as exc:
                    errors.append(f"{url}: {exc}")
            except Exception as exc:
                errors.append(f"{url}: {exc}")
            try:
                target.unlink(missing_ok=True)
            except Exception:
                pass
        raise RuntimeError("抠图模型下载失败，请检查网络后重试（" + "；".join(errors[-2:]) + "）")


# --------------------------------------------------------------------------
# 抠图
# --------------------------------------------------------------------------

def _session():
    global _SESSION
    if _SESSION is None:
        ensure_model()
        from rembg import new_session
        _SESSION = new_session(MODEL_NAME)
    return _SESSION


def cutout_image(img: Image.Image, progress: Optional[Callable[[int, int], None]] = None):
    """把 PIL 图片的主体抠出来，返回 RGBA（背景透明，边缘做了柔化）。"""
    ensure_model(progress)
    from rembg import remove
    session = _session()
    upright = ImageOps.exif_transpose(img).convert("RGB")
    result = remove(upright, session=session, post_process_mask=True)
    if not isinstance(result, Image.Image):
        result = Image.open(result)
    return result.convert("RGBA")


def cutout_copy(source: Path, out_path: Path,
                progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """读取 ``source``，抠图后另存为透明 PNG，返回输出路径。"""
    source = Path(source)
    out_path = Path(out_path)
    with Image.open(source) as img:
        img.load()
        result = cutout_image(img, progress=progress)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(out_path, format="PNG", optimize=True)
    return out_path


def cutout_result_name(source_name: str) -> str:
    return f"{Path(source_name).stem}_cutout.png"


# --------------------------------------------------------------------------
# 消除（OpenCV 图像修复）
# --------------------------------------------------------------------------

def _save_jpeg(upright: Image.Image, out_path: Path, exif_bytes: bytes, icc, quality: int = 95) -> None:
    """像素已经摆正：清掉 Orientation 再写回 EXIF，避免相册二次旋转。"""
    from .cropimage import _strip_orientation

    kwargs = dict(format="JPEG", quality=quality, subsampling=0, optimize=True)
    cleaned = _strip_orientation(exif_bytes)
    if cleaned:
        kwargs["exif"] = cleaned
    if icc:
        kwargs["icc_profile"] = icc
    out_path.parent.mkdir(parents=True, exist_ok=True)
    upright.save(out_path, **kwargs)


def erase_copy(source: Path, box, out_path: Path, radius: int = 5, quality: int = 95) -> Path:
    """用 OpenCV 的 Telea 修复算法抹掉 ``box``（摆正后的像素框）里的内容并另存 JPEG。

    适合去掉路人、电线、水印、杂物：周围像素会向选区里"长"过来补平。
    """
    import cv2
    import numpy as np

    from .cropimage import normalize_box

    source = Path(source)
    out_path = Path(out_path)
    with Image.open(source) as img:
        img.load()
        exif_bytes = img.info.get("exif") or b""
        icc = img.info.get("icc_profile")
        upright = ImageOps.exif_transpose(img).convert("RGB")
    width, height = upright.size
    x, y, box_w, box_h = normalize_box(box, width, height)

    bgr = np.asarray(upright)[:, :, ::-1].copy()
    mask = np.zeros((height, width), dtype=np.uint8)
    mask[y:y + box_h, x:x + box_w] = 255
    fixed = cv2.inpaint(bgr, mask, radius, cv2.INPAINT_TELEA)
    result = Image.fromarray(fixed[:, :, ::-1])
    _save_jpeg(result, out_path, exif_bytes, icc, quality=quality)
    return out_path


def erase_result_name(source_name: str) -> str:
    return f"{Path(source_name).stem}_erased.jpg"
"""视频工具箱：视频去字幕、截取图片帧、截取 GIF 动图。

依赖全部延迟导入：桌面版用 OpenCV 读帧 / 截帧 / 做动图，用随安装包内置的 ffmpeg
（imageio-ffmpeg 自带，无需另装）去除字幕。安卓 APK 里没有这些原生依赖，
:func:`capabilities` 返回全部 False，界面会显示"仅电脑版提供"，不会崩溃。
"""

from __future__ import annotations

import base64
import io
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from PIL import Image

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm",
                  ".3gp", ".flv", ".ts", ".wmv", ".mpg", ".mpeg"}

#: 字幕处理方式：id -> 中文名
SUBTITLE_MODES = (
    ("delogo", "智能擦除"),
    ("blur", "模糊遮挡"),
    ("mosaic", "马赛克"),
)

GIF_MAX_SECONDS = 15.0
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# --------------------------------------------------------------------------
# 能力探测
# --------------------------------------------------------------------------

def _load_cv():
    import cv2  # noqa: F401
    import numpy  # noqa: F401
    return cv2


def ffmpeg_exe() -> Optional[str]:
    """找可用的 ffmpeg：优先用随包内置的（imageio-ffmpeg 自带的二进制）。"""
    try:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            binaries = Path(meipass) / "imageio_ffmpeg" / "binaries"
            if binaries.is_dir():
                for candidate in sorted(binaries.glob("ffmpeg*.exe")):
                    return str(candidate)
    except Exception:
        pass
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return str(exe)
    except Exception:
        pass
    try:
        found = shutil.which("ffmpeg")
        if found:
            return found
    except Exception:
        pass
    return None


def capabilities() -> dict:
    """当前环境能做哪些视频功能：``probe / frame / gif / subtitle``。"""
    has_cv = True
    try:
        _load_cv()
    except Exception:
        has_cv = False
    exe = ffmpeg_exe() or ""
    return {
        "probe": has_cv,
        "frame": has_cv,
        "gif": has_cv,
        "subtitle": bool(has_cv and exe),
        "ffmpeg": exe,
    }


def _run_hidden(args: list[str], timeout: Optional[float] = None):
    return subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        creationflags=_CREATE_NO_WINDOW,
    )


# --------------------------------------------------------------------------
# 读取视频信息 / 取帧
# --------------------------------------------------------------------------

def probe(path: Path) -> dict:
    """读出宽高、帧率、总帧数、时长（秒）、有没有音轨。"""
    cv2 = _load_cv()
    path = Path(path)
    if not path.exists():
        raise RuntimeError("找不到这个视频文件")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError("无法读取这个视频文件（格式不支持或文件损坏）")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not (0.1 < fps < 1000):
            fps = 25.0
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        cap.release()
    if width <= 0 or height <= 0:
        raise RuntimeError("这个视频没有可用的画面尺寸")
    duration = frames / fps if frames > 0 else 0.0
    return {
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "frames": max(0, frames),
        "duration": round(max(0.0, duration), 3),
        "has_audio": has_audio(path),
    }


def has_audio(path: Path) -> bool:
    exe = ffmpeg_exe()
    if not exe:
        return False
    try:
        proc = _run_hidden([exe, "-hide_banner", "-i", str(Path(path))], timeout=15)
    except Exception:
        return False
    text = proc.stderr.decode("utf-8", "ignore")
    return bool(re.search(r"Stream #\d+:\d+.*: Audio:", text))


def _read_frame(cv2, cap, t: float, fps: float):
    """读取时间点 t（秒）的一帧；先按毫秒跳，失败再按帧号跳。"""
    t = max(0.0, float(t))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ok, frame = cap.read()
    except Exception:
        ok, frame = False, None
    if not ok or frame is None:
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
            ok, frame = cap.read()
        except Exception:
            ok, frame = False, None
    if not ok or frame is None:
        raise RuntimeError("这个时间点没有画面（可能超出视频长度）")
    return frame


def _bgr_to_pil(cv2, frame) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))


def preview_uri(path: Path, t: float = 0.0, max_side: int = 720, quality: int = 85) -> str:
    """视频在时间点 t 的画面（data URI），用于界面预览。"""
    cv2 = _load_cv()
    cap = cv2.VideoCapture(str(Path(path)))
    if not cap.isOpened():
        raise RuntimeError("无法读取这个视频文件")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not (0.1 < fps < 1000):
            fps = 25.0
        frame = _read_frame(cv2, cap, t, fps)
    finally:
        cap.release()
    img = _bgr_to_pil(cv2, frame)
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def extract_frame(path: Path, t: float, out_path: Path, max_side: Optional[int] = None) -> Path:
    """把时间点 t 的画面另存为图片（按后缀保存 PNG / JPEG）。"""
    cv2 = _load_cv()
    path = Path(path)
    out_path = Path(out_path)
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError("无法读取这个视频文件")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not (0.1 < fps < 1000):
            fps = 25.0
        frame = _read_frame(cv2, cap, t, fps)
    finally:
        cap.release()
    img = _bgr_to_pil(cv2, frame)
    if max_side and max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = out_path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
    else:
        img.save(out_path, format="PNG", optimize=True)
    return out_path


def make_gif(path: Path, start: float, end: float, out_path: Path,
             width: int = 480, fps: int = 12, max_seconds: float = GIF_MAX_SECONDS,
             progress: Optional[Callable[[float], None]] = None) -> Path:
    """把 [start, end] 这段画面做成循环 GIF 动图。"""
    cv2 = _load_cv()
    path = Path(path)
    out_path = Path(out_path)
    start = max(0.0, float(start))
    end = float(end)
    if end <= start + 0.05:
        raise ValueError("结束时间要大于开始时间")
    if end - start > max_seconds + 1e-6:
        raise ValueError(f"动图片段最长 {max_seconds:.0f} 秒，请缩短范围")
    width = max(64, min(1280, int(width)))
    fps = max(2, min(30, int(fps)))

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError("无法读取这个视频文件")
    frames: list[Image.Image] = []
    try:
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not (0.1 < src_fps < 1000):
            src_fps = 25.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        f_start = int(round(start * src_fps))
        f_end = int(round(end * src_fps))
        if f_end <= f_start:
            f_end = f_start + 1
        if total_frames > 0:
            f_end = min(f_end, total_frames)
        step = max(1.0, src_fps / float(fps))
        cap.set(cv2.CAP_PROP_POS_FRAMES, f_start)
        idx = f_start
        next_keep = 0.0
        span = max(1, f_end - f_start)
        while idx < f_end:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if idx - f_start >= next_keep - 1e-6:
                height, fw = frame.shape[:2]
                new_w = min(width, fw)
                new_h = max(2, int(round(height * new_w / float(fw))))
                if new_w != fw or new_h != height:
                    resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)
                else:
                    resized = frame
                frames.append(_bgr_to_pil(cv2, resized))
                next_keep += step
                if progress is not None:
                    try:
                        progress(min(0.95, (idx - f_start + 1) / span))
                    except Exception:
                        pass
            idx += 1
    finally:
        cap.release()

    if not frames:
        raise RuntimeError("这个时间段没有读到画面")
    actual_fps = max(1.0, src_fps / max(1.0, src_fps / float(fps)))
    duration_ms = max(20, int(round(1000.0 / actual_fps)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
        disposal=2,
    )
    if progress is not None:
        try:
            progress(1.0)
        except Exception:
            pass
    return out_path


# --------------------------------------------------------------------------
# 视频去字幕（ffmpeg）
# --------------------------------------------------------------------------

def _parse_ff_time(text: str) -> float:
    """把 ffmpeg 进度里的 ``out_time=00:00:03.200000`` 解析成秒。"""
    match = re.search(r"out_time=(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match:
        return 0.0
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _clamp_box(box_px, width: int, height: int) -> tuple[int, int, int, int]:
    x, y, w, h = (int(round(float(v))) for v in box_px)
    x = max(0, min(x, width - 2))
    y = max(0, min(y, height - 2))
    w = max(2, min(w, width - x))
    h = max(2, min(h, height - y))
    return x, y, w, h


def _build_filter(width: int, height: int, box: tuple[int, int, int, int], mode: str):
    """返回 (ffmpeg 滤镜参数列表, 说明)。"""
    x, y, w, h = box
    even_scale = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    if mode == "delogo":
        # delogo 要求框不能贴到画面边缘，四周收 1px 再插值擦除
        dx = max(1, min(x, width - 3))
        dy = max(1, min(y, height - 3))
        dw = max(2, min(w, width - dx - 1))
        dh = max(2, min(h, height - dy - 1))
        vf = f"delogo=x={dx}:y={dy}:w={dw}:h={dh}:show=0,{even_scale}"
        return ["-vf", vf, "-map", "0:v:0", "-map", "0:a?"], "delogo"
    if mode == "blur":
        radius = max(4, min(36, min(w, h) // 6))
        pre = f"crop={w}:{h}:{x}:{y},boxblur={radius}:3"
    else:
        mw = max(2, w // 16)
        mh = max(2, h // 16)
        pre = f"crop={w}:{h}:{x}:{y},scale={mw}:{mh}:flags=neighbor,scale={w}:{h}:flags=neighbor"
    graph = (f"[0:v]split=2[base][roi];[roi]{pre}[fx];"
             f"[base][fx]overlay={x}:{y}[v0];[v0]{even_scale}[v]")
    return ["-filter_complex", graph, "-map", "[v]", "-map", "0:a?"], mode


def _run_ffmpeg(args: list[str], total: float, progress, cancel) -> tuple[int, str]:
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=_CREATE_NO_WINDOW,
    )
    tail: list[str] = []
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.strip()
            if line:
                if line.startswith(("out_time=", "frame=", "fps=", "speed=", "bitrate=")):
                    if line.startswith("out_time=") and progress is not None and total > 0:
                        try:
                            progress(min(0.99, max(0.0, _parse_ff_time(line) / total)))
                        except Exception:
                            pass
                else:
                    tail.append(line)
                    if len(tail) > 40:
                        del tail[:10]
            if cancel is not None and cancel.is_set():
                try:
                    proc.terminate()
                except Exception:
                    pass
                break
        code = proc.wait()
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
    return code, "\n".join(tail)


def remove_subtitle(path: Path, out_path: Path, box_px, mode: str = "delogo",
                    duration: float = 0.0,
                    progress: Optional[Callable[[float], None]] = None,
                    cancel: Optional[threading.Event] = None) -> Path:
    """把视频里框选的字幕区域逐帧擦除 / 遮挡，另存为 MP4（保留音频，原视频不变）。"""
    exe = ffmpeg_exe()
    if not exe:
        raise RuntimeError("没有找到可用的 ffmpeg，无法去除字幕")
    path = Path(path)
    out_path = Path(out_path)
    if mode not in ("delogo", "blur", "mosaic"):
        raise ValueError("不支持的处理方式")
    info = probe(path)
    width, height = info["width"], info["height"]
    box = _clamp_box(box_px, width, height)
    filter_args, _kind = _build_filter(width, height, box, mode)
    total = duration or info.get("duration") or 0.0
    out_path.parent.mkdir(parents=True, exist_ok=True)

    def build(audio_args: list[str]) -> list[str]:
        return [exe, "-y", "-hide_banner", "-loglevel", "error", "-nostats",
                "-progress", "pipe:1", "-i", str(path), *filter_args,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", *audio_args,
                "-movflags", "+faststart", str(out_path)]

    audio_candidates = [["-c:a", "copy"]]
    if info.get("has_audio"):
        audio_candidates.append(["-c:a", "aac", "-b:a", "192k"])
    code, log = 1, ""
    for audio_args in audio_candidates:
        if out_path.exists():
            try:
                out_path.unlink()
            except Exception:
                pass
        code, log = _run_ffmpeg(build(audio_args), total, progress, cancel)
        if cancel is not None and cancel.is_set():
            raise RuntimeError("已取消")
        if code == 0 and out_path.exists() and out_path.stat().st_size > 0:
            if progress is not None:
                try:
                    progress(1.0)
                except Exception:
                    pass
            return out_path
    if out_path.exists():
        try:
            out_path.unlink()
        except Exception:
            pass
    reason = (log.strip().splitlines()[-1] if log.strip() else f"ffmpeg 返回码 {code}")
    raise RuntimeError(f"字幕处理失败：{reason}")


# --------------------------------------------------------------------------
# 输出命名
# --------------------------------------------------------------------------

def frame_result_name(source_name: str, t: float) -> str:
    return f"{Path(source_name).stem}_frame_{t:.1f}s.png"


def gif_result_name(source_name: str, start: float, end: float) -> str:
    return f"{Path(source_name).stem}_{start:.1f}-{end:.1f}s.gif"


def subtitle_result_name(source_name: str) -> str:
    return f"{Path(source_name).stem}_nosub.mp4"

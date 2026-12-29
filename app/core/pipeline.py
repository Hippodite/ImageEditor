"""批量处理流水线：选图 → 转 JPEG → 改 EXIF → 备份 → 覆盖 / 另存。

界面层只调用这里的函数，不直接碰 Pillow / piexif，方便单独测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from . import exif, imagefile

SUFFIX_FOR_LOCATION = "_gps"
SUFFIX_FOR_DATE = "_date"


@dataclass
class OpResult:
    source: Path
    ok: bool = False
    message: str = ""
    converted: bool = False
    in_place: bool = False
    exported: Optional[Path] = None

    @property
    def needs_save(self) -> bool:
        """安卓上没拿到原文件权限、只能另存时，界面要提示用户保存。"""
        return bool(self.exported)


def _export_name(source: Path, suffix: str) -> str:
    return f"{source.stem}{suffix}.jpg"


def _export_folder(export_dir, source: Path) -> Optional[Path]:
    """export_dir 可以是一个目录，也可以是"按原图算目录"的函数。"""
    if export_dir is None:
        return None
    if callable(export_dir):
        try:
            return export_dir(source)
        except Exception:
            return None
    return export_dir


def _finish(prepared: imagefile.Prepared, result: OpResult, android: bool,
            export_dir, suffix: str, preserve_times: bool) -> OpResult:
    source = prepared.source
    folder = _export_folder(export_dir, source)
    if android and imagefile.looks_like_app_copy(source):
        # 系统只给了缓存副本，改它没用，直接产出可保存的新文件
        if folder is None:
            result.message = "需要保存到相册"
            return result
        dest = imagefile.save_copy(prepared.work, folder, _export_name(source, suffix))
        result.ok = True
        result.exported = dest
        result.message = "已生成副本，等待保存"
        return result

    imagefile.backup_once(source)
    try:
        imagefile.commit(prepared.work, source, preserve_times=preserve_times)
        result.ok = True
        result.in_place = True
        result.message = "已覆盖原图"
    except PermissionError:
        if folder is None:
            result.message = "没有写入权限"
            return result
        dest = imagefile.save_copy(prepared.work, folder, _export_name(source, suffix))
        result.ok = True
        result.exported = dest
        result.message = "系统不允许改原图，已另存"
    except Exception as exc:
        result.message = f"写入失败：{exc}"
    return result


def apply_location(files: Iterable[Path], lat: float, lon: float, *,
                   android: bool = False,
                   export_dir=None) -> list[OpResult]:
    results: list[OpResult] = []
    for path in files:
        path = Path(path)
        result = OpResult(source=path)
        try:
            prepared = imagefile.prepare(path)
            result.converted = prepared.converted
            try:
                exif.write_gps(prepared.work, lat, lon)
                result = _finish(prepared, result, android, export_dir,
                                 SUFFIX_FOR_LOCATION, preserve_times=True)
            finally:
                imagefile.cleanup(prepared)
        except Exception as exc:
            result.ok = False
            result.message = str(exc)
        results.append(result)
    return results


def apply_datetime(files: Iterable[Path], moment: datetime, *,
                   android: bool = False,
                   export_dir=None) -> list[OpResult]:
    results: list[OpResult] = []
    for path in files:
        path = Path(path)
        result = OpResult(source=path)
        try:
            prepared = imagefile.prepare(path)
            result.converted = prepared.converted
            try:
                exif.write_datetime(prepared.work, moment, sync_file_time=True)
                result = _finish(prepared, result, android, export_dir,
                                 SUFFIX_FOR_DATE, preserve_times=False)
            finally:
                imagefile.cleanup(prepared)
        except Exception as exc:
            result.ok = False
            result.message = str(exc)
        results.append(result)
    return results


def summarize(results: list[OpResult]) -> str:
    total = len(results)
    ok = sum(1 for r in results if r.ok)
    converted = sum(1 for r in results if r.converted)
    pending = sum(1 for r in results if r.needs_save)
    parts = [f"成功 {ok}/{total}"]
    if converted:
        parts.append(f"{converted} 张已转成 JPEG")
    if pending:
        parts.append(f"{pending} 张待保存")
    if ok < total:
        parts.append(f"失败 {total - ok}")
    return "，".join(parts)


def failures(results: list[OpResult]) -> list[OpResult]:
    return [r for r in results if not r.ok]
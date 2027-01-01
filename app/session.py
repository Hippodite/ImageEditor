"""当前选中的图片集合。

三个功能页共用同一份选择：位置和日期会批量作用到全部图片，
裁剪只处理"当前这一张"。任何一处改了选择，所有页面都会收到通知刷新。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from .core import exif

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp",
                  ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif", ".avif"}


class Session:
    def __init__(self) -> None:
        self.files: list[Path] = []
        self.index: int = 0
        self._info: dict[Path, exif.ImageInfo] = {}
        self._listeners: list[Callable[[], None]] = []
        self.pending_exports: list[Path] = []

    # ---------- 订阅 ----------
    def subscribe(self, callback: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback)

    def notify(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                pass

    # ---------- 选择 ----------
    @property
    def count(self) -> int:
        return len(self.files)

    @property
    def current(self) -> Optional[Path]:
        if not self.files:
            return None
        self.index = max(0, min(self.index, len(self.files) - 1))
        return self.files[self.index]

    def name_of(self, path: Optional[Path] = None) -> str:
        target = path or self.current
        return target.name if target else "还没有选图片"

    def set_files(self, paths: list[Path]) -> None:
        cleaned: list[Path] = []
        seen = set()
        for path in paths:
            path = Path(path)
            if path in seen:
                continue
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            seen.add(path)
            cleaned.append(path)
        self.files = cleaned
        self.index = 0
        self._info.clear()
        self.notify()

    def add_files(self, paths: list[Path]) -> int:
        """追加图片到当前列表（不丢已有文件），并选中第一张新加入的。返回新增张数。"""
        added: list[Path] = []
        for path in paths:
            path = Path(path)
            if path in self.files or path in added:
                continue
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            added.append(path)
        if not added:
            return 0
        first_new = len(self.files) + 0
        self.files.extend(added)
        self.index = first_new
        self.notify()
        return len(added)

    def select_index(self, index: int) -> None:
        """直接切到列表里第 index 张（左侧文件面板点哪张就切哪张）。"""
        if not self.files:
            return
        index = max(0, min(int(index), len(self.files) - 1))
        self.index = index
        self.notify()

    def clear(self) -> None:
        if not self.files:
            return
        self.files = []
        self.index = 0
        self._info.clear()
        self.notify()

    def remove(self, path: Path) -> None:
        if path in self.files:
            self.files.remove(path)
            self._info.pop(path, None)
            self.index = min(self.index, max(0, len(self.files) - 1))
            self.notify()

    def step(self, delta: int) -> None:
        if not self.files:
            return
        self.index = (self.index + delta) % len(self.files)
        self.notify()

    # ---------- 图片信息 ----------
    def info(self, path: Optional[Path] = None, refresh: bool = False) -> Optional[exif.ImageInfo]:
        target = path or self.current
        if target is None:
            return None
        if refresh or target not in self._info:
            self._info[target] = exif.read_info(target)
        return self._info[target]

    def invalidate(self, path: Optional[Path] = None) -> None:
        if path is None:
            self._info.clear()
        else:
            self._info.pop(Path(path), None)

    # ---------- 待保存结果（安卓） ----------
    def add_exports(self, paths: list[Path]) -> None:
        for path in paths:
            if path and path not in self.pending_exports:
                self.pending_exports.append(Path(path))

    def clear_exports(self) -> None:
        self.pending_exports.clear()

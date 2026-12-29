"""功能页统一接口。

新增一个功能页只需要三步（详见 docs/开发与扩展指南.md）：
1. 在这个目录新建 ``xxx.py``，写一个继承 :class:`Feature` 的类；
2. 实现 ``build(ctx)`` 返回一个 ``ft.Control``，并把页面实例存到 ``self.view``；
3. 把它加进 ``app/features/__init__.py`` 的 ``ALL_FEATURES``。
"""

from __future__ import annotations

from typing import Optional

import flet as ft

from ..context import AppCtx


class Feature:
    """一个功能页的身份证 + 构建入口。"""

    id: str = ""
    title: str = ""
    icon: str = ft.Icons.CIRCLE
    hint: str = ""

    view: Optional[object] = None

    def build(self, ctx: AppCtx) -> ft.Control:
        raise NotImplementedError

    # 页面被切到前台 / 窗口尺寸变化时，外壳会转给页面自己处理
    def on_show(self) -> None:
        view = self.view
        if view is not None and hasattr(view, "on_show"):
            view.on_show()

    def on_resize(self) -> None:
        view = self.view
        if view is not None and hasattr(view, "on_resize"):
            view.on_resize()
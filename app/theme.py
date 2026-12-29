"""视觉规范：一份颜色、字阶、间距和一个按钮样式，所有页面共用。

配色取自相纸与墨：米白纸面、近黑正文、深青作唯一强调色；深色模式反过来。
颜色和圆角只在这里定义，页面里不要再写死色值。

深浅色切换靠 :func:`apply` 改写本模块里的颜色常量，
所以界面重建一次就会整套换色（页面里读到的永远是当前的 ``theme.XXX``）。
"""

from __future__ import annotations

import flet as ft

# --------------------------------------------------------------------------
# 两套色板
# --------------------------------------------------------------------------

LIGHT = {
    "PAPER": "#F6F3ED",        # 页面底色（相纸）
    "SURFACE": "#FFFFFF",      # 卡片
    "SURFACE_ALT": "#FBFAF6",  # 次级卡片
    "INK": "#16150F",          # 主文字
    "INK_SOFT": "#4B463D",     # 正文
    "MUTED": "#7C766B",        # 说明文字
    "LINE": "#E4DED1",         # 分隔线 / 描边
    "ACCENT": "#13655B",       # 强调色（深青）
    "ACCENT_SOFT": "#E5EFEC",  # 强调色浅底
    "ACCENT_LINE": "#BFD6D0",
    "ON_ACCENT": "#FFFFFF",    # 强调色上面的字
    "WARN": "#A24B2C",         # 警示 / 失败
    "STAGE": "#14140F",        # 裁剪舞台底色
    "WHITE": "#FFFFFF",
    "TOAST": "#24231C",
}

DARK = {
    "PAPER": "#14130E",
    "SURFACE": "#1E1C15",
    "SURFACE_ALT": "#23211A",
    "INK": "#F3F0E7",
    "INK_SOFT": "#C9C3B4",
    "MUTED": "#8C8677",
    "LINE": "#322F26",
    "ACCENT": "#6BC3B2",
    "ACCENT_SOFT": "#1C332E",
    "ACCENT_LINE": "#2F4F48",
    "ON_ACCENT": "#0C211D",
    "WARN": "#D9885F",
    "STAGE": "#0B0A07",
    "WHITE": "#FFFFFF",
    "TOAST": "#F3F0E7",
}

DARK_MODE = False


def apply(dark: bool) -> None:
    """切换色板。之后要调用 :func:`recolor` 把已经建好的界面换成新颜色。"""
    global DARK_MODE
    DARK_MODE = bool(dark)
    globals().update(DARK if dark else LIGHT)


def _mapping() -> dict[str, str]:
    """旧颜色 -> 新颜色。两套色板键名一一对应，直接配对即可。"""
    return {LIGHT[key].upper(): DARK[key] for key in LIGHT}


def recolor(control, dark: bool | None = None, _seen: set | None = None) -> None:
    """就地替换控件树里的颜色，避免重建界面（重建会让桌面窗口退出）。

    只在控件里出现"另一套色板里的颜色"时才改，其它字符串（文字、图标名）原样保留。
    """
    if dark is None:
        dark = DARK_MODE
    pairs = _mapping()
    mapping = pairs if dark else {v.upper(): k for k, v in pairs.items()}
    seen = _seen if _seen is not None else set()
    _walk(control, mapping, seen)


def _walk(obj, mapping: dict[str, str], seen: set) -> None:
    if obj is None:
        return
    if isinstance(obj, (int, float, bool, bytes)):
        return
    if isinstance(obj, str):
        return
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, (list, tuple)):
        for item in obj:
            _walk(item, mapping, seen)
        return
    if isinstance(obj, dict):
        for key in list(obj.keys()):
            value = obj[key]
            if isinstance(value, str):
                new = mapping.get(value.upper())
                if new:
                    obj[key] = new
            else:
                _walk(value, mapping, seen)
        return
    fields = getattr(obj, "__dataclass_fields__", None)
    if not fields:
        return
    for name in fields:
        try:
            value = getattr(obj, name)
        except Exception:
            continue
        if isinstance(value, str):
            new = mapping.get(value.upper())
            if new:
                try:
                    setattr(obj, name, new)
                except Exception:
                    pass
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str):
                    new = mapping.get(item.upper())
                    if new:
                        value[index] = new
                else:
                    _walk(item, mapping, seen)
        else:
            _walk(value, mapping, seen)


apply(False)

# 兼容旧写法：下面这些名字在 apply() 之后依然可读
PAPER = LIGHT["PAPER"]
SURFACE = LIGHT["SURFACE"]
SURFACE_ALT = LIGHT["SURFACE_ALT"]
INK = LIGHT["INK"]
INK_SOFT = LIGHT["INK_SOFT"]
MUTED = LIGHT["MUTED"]
LINE = LIGHT["LINE"]
ACCENT = LIGHT["ACCENT"]
ACCENT_SOFT = LIGHT["ACCENT_SOFT"]
ACCENT_LINE = LIGHT["ACCENT_LINE"]
ON_ACCENT = LIGHT["ON_ACCENT"]
WARN = LIGHT["WARN"]
STAGE = LIGHT["STAGE"]
WHITE = LIGHT["WHITE"]
TOAST = LIGHT["TOAST"]

# --------------------------------------------------------------------------
# 尺寸
# --------------------------------------------------------------------------

RADIUS_CARD = 16
RADIUS_CONTROL = 12
PAD_PAGE = 16
GAP = 16


# --------------------------------------------------------------------------
# 文字
# --------------------------------------------------------------------------

def display(text: str, size: int = 26) -> ft.Text:
    return ft.Text(text, size=size, weight=ft.FontWeight.W_600, color=INK)


def title(text: str, size: int = 20) -> ft.Text:
    return ft.Text(text, size=size, weight=ft.FontWeight.W_600, color=INK)


def label(text: str) -> ft.Text:
    """小节标题：小一号、灰色、字重偏重，靠字重而不是大写来分层。"""
    return ft.Text(text, size=13, weight=ft.FontWeight.W_600, color=MUTED)


def body(text: str, size: int = 14, color: str | None = None) -> ft.Text:
    return ft.Text(text, size=size, color=color or INK_SOFT)


def note(text: str) -> ft.Text:
    return ft.Text(text, size=12, color=MUTED)


def value(text: str, size: int = 14) -> ft.Text:
    return ft.Text(text, size=size, color=INK, selectable=True)


# --------------------------------------------------------------------------
# 容器
# --------------------------------------------------------------------------

def panel(content: ft.Control, padding: int = 16, spacing: int = 12,
          color: str | None = None) -> ft.Container:
    return ft.Container(
        content=ft.Column([content] if not isinstance(content, ft.Column) else content.controls,
                          spacing=spacing, tight=True),
        padding=padding,
        bgcolor=color or SURFACE,
        border=ft.Border.all(1, LINE),
        border_radius=RADIUS_CARD,
    )


def hairline(width=None) -> ft.Container:
    return ft.Container(height=1, bgcolor=LINE, width=width)


def kv_row(name: str, value_control: ft.Control, label_width: int = 68) -> ft.Row:
    return ft.Row(
        [
            ft.Container(width=label_width, content=label(name)),
            ft.Container(content=value_control, expand=True),
        ],
        vertical_alignment=ft.CrossAxisAlignment.START,
        spacing=8,
    )


# --------------------------------------------------------------------------
# 按钮
# --------------------------------------------------------------------------

def _shape(radius: int = RADIUS_CONTROL):
    return ft.RoundedRectangleBorder(radius=radius)


def primary(text: str, on_click=None, icon: str | None = None, expand: bool = True,
            disabled: bool = False, key: str | None = None) -> ft.Button:
    return ft.Button(
        content=text,
        icon=icon,
        on_click=on_click,
        disabled=disabled,
        key=key,
        height=50,
        expand=expand,
        bgcolor=ACCENT,
        color=ON_ACCENT,
        elevation=0,
        style=ft.ButtonStyle(
            shape=_shape(),
            padding=ft.Padding.symmetric(horizontal=16, vertical=12),
            text_style=ft.TextStyle(size=15, weight=ft.FontWeight.W_600),
            overlay_color=ACCENT_SOFT,
            elevation={ft.ControlState.DEFAULT: 0, ft.ControlState.HOVERED: 1},
        ),
    )


def secondary(text: str, on_click=None, icon: str | None = None, expand: bool = False,
              disabled: bool = False) -> ft.Button:
    style = ft.ButtonStyle(
        shape=_shape(),
        padding=ft.Padding.symmetric(horizontal=14, vertical=10),
        text_style=ft.TextStyle(size=14, weight=ft.FontWeight.W_500),
        color=INK,
        overlay_color=ACCENT_SOFT,
        side={ft.ControlState.DEFAULT: ft.BorderSide(1, LINE)},
    )
    return ft.Button(content=text, icon=icon, on_click=on_click, expand=expand,
                     disabled=disabled, height=44, bgcolor=SURFACE, style=style)


def quiet_button(text: str, on_click=None, icon: str | None = None) -> ft.TextButton:
    return ft.TextButton(
        content=text,
        icon=icon,
        on_click=on_click,
        style=ft.ButtonStyle(
            color=ACCENT,
            padding=ft.Padding.symmetric(horizontal=8, vertical=6),
            text_style=ft.TextStyle(size=13, weight=ft.FontWeight.W_600),
        ),
    )


def chip(text: str, selected: bool, on_click, width: int = 78, pad: int = 12) -> ft.Container:
    """可选中的小方块，用来代替 SegmentedButton（更好控样式）。

    宽度必须显式给，否则在 Row 里会被拉成整行，看上去像一条横幅。
    ``pad`` 是左右内边距，一排要放很多个选项时可以收到 8。
    """
    return ft.Container(
        content=ft.Text(
            text,
            size=13,
            weight=ft.FontWeight.W_600 if selected else ft.FontWeight.W_400,
            color=ACCENT if selected else INK_SOFT,
            text_align=ft.TextAlign.CENTER,
            no_wrap=True,
        ),
        bgcolor=ACCENT_SOFT if selected else SURFACE,
        border=ft.Border.all(1, ACCENT_LINE if selected else LINE),
        border_radius=10,
        padding=ft.Padding.symmetric(horizontal=pad, vertical=9),
        on_click=on_click,
        width=width,
        alignment=ft.Alignment.CENTER,
    )


def icon_action(icon: str, tooltip: str, on_click, color: str | None = None,
                size: int = 20) -> ft.IconButton:
    return ft.IconButton(icon=icon, icon_size=size, icon_color=color or INK_SOFT,
                         tooltip=tooltip, on_click=on_click, padding=6)


def field(label_text: str, hint: str = "", value: str = "", *, expand: bool = True,
          width: int | None = None, prefix_icon: str | None = None,
          on_change=None, on_blur=None, on_submit=None, multiline: bool = False,
          keyboard=None, dense: bool = False) -> ft.TextField:
    return ft.TextField(
        label=label_text,
        hint_text=hint or None,
        value=value,
        expand=expand,
        width=width,
        prefix_icon=prefix_icon,
        dense=dense,
        multiline=multiline,
        keyboard_type=keyboard,
        on_change=on_change,
        on_blur=on_blur,
        on_submit=on_submit,
        border_radius=RADIUS_CONTROL,
        border_color=LINE,
        focused_border_color=ACCENT,
        filled=True,
        fill_color=SURFACE,
        text_style=ft.TextStyle(size=15, color=INK),
        label_style=ft.TextStyle(size=13, color=MUTED),
        content_padding=ft.Padding.symmetric(horizontal=14, vertical=14),
        cursor_color=ACCENT,
    )


def spacer(height: int = 0, width: int = 0) -> ft.Container:
    return ft.Container(width=width or None, height=height or None)
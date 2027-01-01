"""功能页注册表 —— 想加一个新功能，只改这一个文件。

``ALL_FEATURES`` 的顺序就是左侧图标栏的默认顺序，
用户长按拖拽后的顺序会存在本地，下次启动按记忆的顺序排。
"""

from __future__ import annotations

from .adjust import AdjustFeature
from .ai import AiFeature
from .base import Feature
from .convert import ConvertFeature
from .create import CreateFeature
from .crop import CropFeature
from .date import DateFeature
from .location import LocationFeature
from .video import VideoFeature

ALL_FEATURES: list[Feature] = [
    LocationFeature(),
    CropFeature(),
    DateFeature(),
    AdjustFeature(),
    ConvertFeature(),
    CreateFeature(),
    AiFeature(),
    VideoFeature(),
]


def resolve_order(saved: list[str] | None) -> list[Feature]:
    """把用户保存的顺序和当前的功能列表对齐：新增的补到最后，失效的丢掉。"""
    by_id = {feature.id: feature for feature in ALL_FEATURES}
    ordered: list[Feature] = []
    for feature_id in saved or []:
        feature = by_id.pop(feature_id, None)
        if feature is not None:
            ordered.append(feature)
    ordered.extend(by_id.values())
    return ordered


__all__ = ["Feature", "ALL_FEATURES", "resolve_order"]

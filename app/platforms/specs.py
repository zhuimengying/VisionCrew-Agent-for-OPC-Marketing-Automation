"""平台规格注册表。

原实现把平台尺寸写成：

    if platform == "小红书" or platform == "抖音": return "1024x1536"
    if platform == "电商主图": return "1024x1024"
    return "1024x1024"

三个问题：平台名必须精确匹配（带空格或英文名就失效）、未知平台被静默当成
1024x1024、每加一个平台都要改控制流。

现在平台是一份**数据**：加平台 = 往元组里加一行，不需要改任何判断逻辑，
也不会碰其他模块。V0.4 的「平台模板」直接在这里长出来。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class PlatformSpec:
    """一个平台的素材规格。"""

    key: str
    name: str
    size: str
    aspect_ratio: str
    title_max_chars: int
    selling_point_count: int
    cta_style: str
    notes: str
    aliases: tuple[str, ...] = ()


_PLATFORM_SPECS: tuple[PlatformSpec, ...] = (
    PlatformSpec(
        key="xiaohongshu",
        name="小红书",
        aliases=("xiaohongshu", "xhs", "red", "rednote"),
        size="1024x1536",
        aspect_ratio="3:4",
        title_max_chars=20,
        selling_point_count=3,
        cta_style="口语化、种草感、强调真实使用体验",
        notes="首图承担主要信息量；标题短、卖点具体、必须带使用场景",
    ),
    PlatformSpec(
        key="douyin",
        name="抖音",
        aliases=("douyin", "tiktok", "dy"),
        size="1024x1536",
        aspect_ratio="3:4",
        title_max_chars=15,
        selling_point_count=3,
        cta_style="强冲击、短句、前置利益点",
        notes="移动端竖屏；文字要大到一眼可读，避免长句",
    ),
    PlatformSpec(
        key="ecommerce",
        name="电商主图",
        aliases=("ecommerce", "e-commerce", "主图", "taobao", "tmall", "jd"),
        size="1024x1024",
        aspect_ratio="1:1",
        title_max_chars=12,
        selling_point_count=3,
        cta_style="卖点直给、促销感",
        notes="方图；产品占比大，卖点以标签形式排布",
    ),
    PlatformSpec(
        key="moments",
        name="朋友圈海报",
        aliases=("朋友圈", "朋友圈海报", "moments", "poster", "wechat"),
        size="1024x1024",
        aspect_ratio="1:1",
        title_max_chars=18,
        selling_point_count=2,
        cta_style="克制、生活化，弱促销",
        notes="信息量要少，避免硬广语气",
    ),
)

#: 未收录平台使用的兜底规格
UNKNOWN_PLATFORM = PlatformSpec(
    key="__unknown__",
    name="通用平台",
    aliases=(),
    size="1024x1024",
    aspect_ratio="1:1",
    title_max_chars=16,
    selling_point_count=3,
    cta_style="简洁直接",
    notes="未收录的平台，按通用方形规格输出",
)

_ALIAS_INDEX: dict[str, PlatformSpec] = {}
for _spec in _PLATFORM_SPECS:
    for _alias in (_spec.key, _spec.name, *_spec.aliases):
        _ALIAS_INDEX[_alias.casefold()] = _spec
del _spec, _alias


@dataclass(frozen=True, slots=True)
class ResolvedPlatform:
    """平台名解析结果。"""

    spec: PlatformSpec
    #: 归一化后的展示名，作为素材字典的 key
    display_name: str
    #: 用户原始输入
    requested_name: str
    #: 是否命中了注册表
    matched: bool


def resolve_platform(raw: str) -> ResolvedPlatform:
    """解析单个平台名。未收录时返回兜底规格并标记 matched=False。"""
    name = (raw or "").strip()
    if not name:
        raise ValueError("平台名不能为空")

    spec = _ALIAS_INDEX.get(name.casefold())
    if spec is not None:
        return ResolvedPlatform(
            spec=spec,
            display_name=spec.name,
            requested_name=name,
            matched=True,
        )
    return ResolvedPlatform(
        spec=UNKNOWN_PLATFORM,
        display_name=name,
        requested_name=name,
        matched=False,
    )


def normalize_platforms(names: Iterable[str]) -> list[ResolvedPlatform]:
    """批量解析并按平台身份去重，同时保留用户输入顺序。

    注意去重键的取法：命中注册表的按 `spec.key` 去重（小红书 / xiaohongshu
    视为同一个），未命中的按原始名去重。若统一按 `spec.key` 去重，
    所有未收录平台都会共享 `__unknown__` 从而被错误地合并成一个。
    """
    resolved: list[ResolvedPlatform] = []
    seen: set[str] = set()
    for raw in names:
        item = resolve_platform(raw)
        if item.matched:
            dedupe_key = f"spec:{item.spec.key}"
        else:
            dedupe_key = f"raw:{item.display_name.casefold()}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        resolved.append(item)
    return resolved


def all_specs() -> tuple[PlatformSpec, ...]:
    return _PLATFORM_SPECS


def platform_catalog() -> list[dict[str, object]]:
    """给 /api/platforms 用的可序列化清单。"""
    return [
        {
            "key": spec.key,
            "name": spec.name,
            "aliases": list(spec.aliases),
            "size": spec.size,
            "aspect_ratio": spec.aspect_ratio,
            "title_max_chars": spec.title_max_chars,
            "selling_point_count": spec.selling_point_count,
            "cta_style": spec.cta_style,
            "notes": spec.notes,
        }
        for spec in _PLATFORM_SPECS
    ]


__all__ = [
    "UNKNOWN_PLATFORM",
    "PlatformSpec",
    "ResolvedPlatform",
    "all_specs",
    "normalize_platforms",
    "platform_catalog",
    "resolve_platform",
]

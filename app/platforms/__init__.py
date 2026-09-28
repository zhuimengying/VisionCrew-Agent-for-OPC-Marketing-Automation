"""平台规格层：把「平台」当数据而不是分支。"""

from app.platforms.specs import (
    UNKNOWN_PLATFORM,
    PlatformSpec,
    ResolvedPlatform,
    all_specs,
    normalize_platforms,
    platform_catalog,
    resolve_platform,
)

__all__ = [
    "UNKNOWN_PLATFORM",
    "PlatformSpec",
    "ResolvedPlatform",
    "all_specs",
    "normalize_platforms",
    "platform_catalog",
    "resolve_platform",
]

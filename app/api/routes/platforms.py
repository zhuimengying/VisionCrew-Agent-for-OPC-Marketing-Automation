"""平台规格接口。

前端可以据此渲染平台选择器，而不必把平台清单硬编码在 JS 里——
新增平台只需要改 `platforms/specs.py` 一处。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.platforms.specs import platform_catalog

router = APIRouter(prefix="/platforms", tags=["platforms"])


@router.get("", summary="可用平台规格")
async def list_platforms() -> list[dict[str, Any]]:
    return platform_catalog()


__all__ = ["router"]

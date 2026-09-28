"""系统类接口：健康检查与能力自述。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.api.deps import ContainerDep

router = APIRouter(tags=["system"])


@router.get("/health", summary="健康检查")
async def health(container: ContainerDep) -> dict[str, Any]:
    """返回服务状态与当前生效的能力配置。

    `describe()` 只暴露非敏感字段，可以安全地用于排查
    「为什么这次生成走的是演示数据」这类问题。
    """
    return {"status": "ok", **container.settings.describe()}


__all__ = ["router"]

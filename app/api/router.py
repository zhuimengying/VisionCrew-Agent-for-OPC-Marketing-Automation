"""API 路由汇总。

统一挂在 `/api` 前缀下，新增资源只需要加一个 routes 模块并在此 include。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import auth, campaigns, health, platforms

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(campaigns.router)
api_router.include_router(platforms.router)

__all__ = ["api_router"]

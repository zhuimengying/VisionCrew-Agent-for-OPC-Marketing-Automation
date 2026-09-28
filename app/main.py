"""FastAPI 应用工厂与启动入口。

本地启动：

    uvicorn app.main:app --reload
    # 或
    python -m app.main
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.middleware import RequestContextMiddleware
from app.api.router import api_router
from app.bootstrap import build_container
from app.config import Settings, get_settings
from app.errors import VisionCrewError
from app.logging_setup import configure_logging, get_logger

logger = get_logger("app.main")

_DESCRIPTION = (
    "面向 OPC 的多智能体营销内容生成与自优化系统。"
    "策划、文案、视觉、评审、优化五个 Agent 串行协作，"
    "输出小红书 / 抖音 / 电商主图等多平台营销素材。"
)


async def _visioncrew_error_handler(request: Request, exc: VisionCrewError) -> JSONResponse:
    """把项目内可预期异常统一转成结构化 500。

    返回请求 ID，便于前端报错时直接去日志里定位同一次请求。
    """
    request_id = getattr(request.state, "request_id", None)
    logger.error(
        "[%s] 可预期错误 %s：%s",
        request_id,
        type(exc).__name__,
        exc,
        exc_info=True,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": str(exc),
            "error_type": type(exc).__name__,
            "request_id": request_id,
        },
    )


def _mount_static(app: FastAPI, settings: Settings) -> None:
    """挂载生成图片与前端静态页。

    挂在最后，确保 `/api/*` 路由优先匹配。
    """
    settings.ensure_directories()
    app.mount(
        "/generated",
        StaticFiles(directory=str(settings.images_dir)),
        name="generated",
    )

    if settings.static_dir.is_dir():
        app.mount(
            "/",
            StaticFiles(directory=str(settings.static_dir), html=True),
            name="static",
        )
    else:
        logger.warning("静态目录不存在，跳过挂载：%s", settings.static_dir)


def create_app(settings: Settings | None = None) -> FastAPI:
    """构造应用。

    容器在这里**同步**建好并挂到 `app.state`，而不是等到 lifespan 启动——
    这样测试用 ASGITransport 时不需要额外管理 lifespan 就能拿到依赖。
    """
    resolved = settings or get_settings()
    configure_logging(resolved.log_level)

    container = build_container(resolved)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "启动 %s v%s（demo_mode=%s，LLM=%s，Image=%s）",
            resolved.app_name,
            resolved.app_version,
            resolved.demo_mode,
            type(container.llm).__name__,
            type(container.image).__name__,
        )
        try:
            yield
        finally:
            await container.aclose()
            logger.info("已释放模型连接池")

    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        description=_DESCRIPTION,
        lifespan=lifespan,
    )
    application.state.container = container

    application.add_middleware(RequestContextMiddleware)
    # 注意 allow_credentials 必须为 False：按 CORS 规范，
    # 通配来源 "*" 与凭据同时出现时浏览器会直接拒绝响应。
    # 原实现两者都开，实际是无效配置。本服务前端同源，无需凭据。
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.add_exception_handler(VisionCrewError, _visioncrew_error_handler)
    application.include_router(api_router)
    _mount_static(application, resolved)

    return application


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)

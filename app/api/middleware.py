"""HTTP 中间件：请求关联 ID 与耗时观测。

原实现没有任何请求级日志，出问题时只能靠猜。这里给每个请求分配一个 ID
（响应头也会带上），前端报错时可以直接拿这个 ID 去日志里定位。
"""

from __future__ import annotations

import time
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.logging_setup import get_logger

logger = get_logger("app.api.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid4().hex[:12]
        request.state.request_id = request_id
        started = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            elapsed = (time.perf_counter() - started) * 1000
            logger.exception(
                "[%s] %s %s 处理失败（%.1fms）",
                request_id,
                request.method,
                request.url.path,
                elapsed,
            )
            raise

        elapsed = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed:.1f}"

        # 静态资源访问量大且无诊断价值，降到 DEBUG
        if request.url.path.startswith("/api"):
            logger.info(
                "[%s] %s %s -> %s (%.1fms)",
                request_id,
                request.method,
                request.url.path,
                response.status_code,
                elapsed,
            )
        else:
            logger.debug(
                "[%s] %s %s -> %s (%.1fms)",
                request_id,
                request.method,
                request.url.path,
                response.status_code,
                elapsed,
            )
        return response


__all__ = ["RequestContextMiddleware"]

"""测试替身：把外部依赖换成可控的假实现。

因为我们全程依赖注入，这里不需要 monkeypatch 任何东西，
直接把替身传给构造函数即可。
"""

from __future__ import annotations

from typing import Any

from app.models.assets import ImageAsset, ImageRequest


class StubLLMClient:
    """可编程的 LLM 替身。

    - 不传 responses：永远返回 fallback（等价于演示模式）
    - 传 responses：按顺序返回预设字典
    - 传 error：每次调用都抛该异常
    """

    def __init__(
        self,
        responses: list[dict[str, Any]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._responses = list(responses or [])
        self._error = error
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        self.calls.append({"system": system, "user": user, "fallback": fallback})
        if self._error is not None:
            raise self._error
        if self._responses:
            return self._responses.pop(0)
        return dict(fallback)

    async def aclose(self) -> None:
        return None


class StubImageClient:
    """图像替身：记录收到的请求，返回预设结果。"""

    def __init__(
        self,
        *,
        status: str = "demo",
        error: str | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self._status = status
        self._error = error
        self._raise = raise_error
        self.requests: list[ImageRequest] = []

    async def generate(self, request: ImageRequest) -> ImageAsset:
        self.requests.append(request)
        if self._raise is not None:
            raise self._raise
        failed = self._status == "failed"
        return ImageAsset(
            status=self._status,  # type: ignore[arg-type]
            image_url=None if failed else f"stub://{request.platform}",
            source="stub",
            prompt=request.prompt,
            error=self._error,
        )

    async def aclose(self) -> None:
        return None


__all__ = ["StubImageClient", "StubLLMClient"]

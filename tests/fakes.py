"""测试替身：把外部依赖换成可控的假实现。

因为我们全程依赖注入，这里不需要 monkeypatch 任何东西，
直接把替身传给构造函数即可。
"""

from __future__ import annotations

from typing import Any

from app.models.assets import ImageAsset, ImageRequest
from app.models.vision import OCRRequest, OCRResult, TextRegion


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


def make_region(
    text: str,
    *,
    height_ratio: float = 0.05,
    contrast: float | None = 6.0,
    near_edge: bool = False,
    confidence: float = 0.9,
) -> TextRegion:
    """构造一个文字块，默认取「一切正常」的值。

    测试只关心要偏离默认值的那一两个字段，其余交给这里，
    免得每个用例都写一长串 kwargs 把重点淹没。
    """
    return TextRegion(
        text=text,
        confidence=confidence,
        height=height_ratio * 1000,
        height_ratio=height_ratio,
        contrast_ratio=contrast,
        near_edge=near_edge,
    )


class StubOCRClient:
    """文字识别替身：可编排结果，也可模拟后端不可用或直接抛错。"""

    def __init__(
        self,
        *,
        regions: list[TextRegion] | None = None,
        status: str = "ok",
        available: bool = True,
        backend: str = "stub",
        error: str | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self._regions = list(regions or [])
        self._status = status
        self._available = available
        self._backend = backend
        self._error = error
        self._raise = raise_error
        self.requests: list[OCRRequest] = []

    @property
    def backend(self) -> str:
        return self._backend

    @property
    def available(self) -> bool:
        return self._available

    async def extract(self, request: OCRRequest) -> OCRResult:
        self.requests.append(request)
        if self._raise is not None:
            raise self._raise
        return OCRResult(
            status=self._status,  # type: ignore[arg-type]
            backend=self._backend,
            # 只有识别成功才带回文字块，避免替身比真实实现「更宽容」
            regions=list(self._regions) if self._status == "ok" else [],
            error=self._error,
        )

    async def aclose(self) -> None:
        return None


__all__ = ["StubImageClient", "StubLLMClient", "StubOCRClient", "make_region"]

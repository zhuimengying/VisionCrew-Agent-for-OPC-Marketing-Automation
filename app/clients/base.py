"""外部依赖的抽象契约。

用 Protocol（结构化子类型）而不是抽象基类，是为了让替换实现不需要继承：
只要方法签名对得上，自定义的 Provider 实现就是合法的 LLMClient，
不必 import 本项目的任何基类。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from app.models.assets import ImageAsset, ImageRequest
from app.models.vision import OCRRequest, OCRResult


@runtime_checkable
class LLMClient(Protocol):
    """文本模型客户端。"""

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        """返回一个 JSON 对象。

        约定：
        - **失败要抛异常**（`LLMError` 及其子类），而不是返回兜底值。
          由 Agent 决定降级方式，客户端不替上层做决定；
        - `fallback` 供演示实现直接返回，真实实现可以忽略它。
        """
        ...

    async def aclose(self) -> None:
        """释放自身独占的资源。

        注意：共享的 HTTP 连接池由容器持有和关闭，这里不要关它。
        """
        ...


@runtime_checkable
class ImageClient(Protocol):
    """图像生成客户端。"""

    async def generate(self, request: ImageRequest) -> ImageAsset:
        """生成一张图。

        约定：**本方法不抛异常**。任何失败都编码进 `ImageAsset.status`
        （`failed` + `error` 字段），并尽量给出 `fallback_image_url`。
        这样多平台并发生成时，单个平台失败不会拖垮整批素材。
        """
        ...

    async def aclose(self) -> None:
        ...


@runtime_checkable
class OCRClient(Protocol):
    """文字识别客户端（V0.3 的图文评审用）。

    与 `ImageClient` 同一约定：**本方法不抛异常**。失败与「后端不可用」
    都编码进 `OCRResult.status`，因为可读性与一致性只是加分项，
    识别不出来不该让整次生成失败。
    """

    @property
    def backend(self) -> str:
        """后端标识，用于在响应里说明「谁认的字」。"""
        ...

    @property
    def available(self) -> bool:
        """后端是否可用。

        为 False 时调用方应当直接跳过识别，而不是等一次注定失败的超时。
        """
        ...

    async def extract(self, request: OCRRequest) -> OCRResult:
        """识别图片中的文字，并带上判读可读性所需的事实。"""
        ...

    async def aclose(self) -> None:
        ...


__all__ = ["ImageClient", "LLMClient", "OCRClient"]

"""外部依赖的抽象契约。

用 Protocol（结构化子类型）而不是抽象基类，是为了让替换实现不需要继承：
只要方法签名对得上，自定义的本地模型 Provider 就是合法的 LLMClient，
不必 import 本项目的任何基类。这直接服务于 V0.5 的「多 Provider 架构」。
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from app.models.assets import ImageAsset, ImageRequest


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
        这个钩子的存在是为了将来「持有 GPU 显存」的本地 Provider。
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


__all__ = ["ImageClient", "LLMClient"]

"""客户端工厂 / Provider 注册表。

这是「多 Provider 架构」的落点。要接入新的实现，只需要：

    def _build_custom(settings, http) -> LLMClient:
        return MyClient(...)

    register_llm_provider("custom", _build_custom)

然后设 `LLM_PROVIDER=custom` 即可，不必修改任何既有代码。

选择逻辑集中在 `build_*` 里，业务代码只依赖 `LLMClient` / `ImageClient` /
`OCRClient` 这几个协议，不知道具体实现是谁。
"""

from __future__ import annotations

from typing import Callable

import httpx

from app.clients.base import ImageClient, LLMClient, OCRClient
from app.clients.image import DemoImageClient, OpenAICompatibleImageClient
from app.clients.llm import DemoLLMClient, OpenAICompatibleLLMClient
from app.clients.ocr import NullOCRClient, RapidOCRClient
from app.config import Settings
from app.errors import ConfigurationError

LLMBuilder = Callable[[Settings, httpx.AsyncClient], LLMClient]
ImageBuilder = Callable[[Settings, httpx.AsyncClient], ImageClient]
OCRBuilder = Callable[[Settings, httpx.AsyncClient], OCRClient]

#: 没装 OCR 依赖时的统一提示，避免三处各写一遍
_MISSING_OCR_HINT = "未安装 rapidocr，无法做图文评审（pip install rapidocr）"

_LLM_BUILDERS: dict[str, LLMBuilder] = {}
_IMAGE_BUILDERS: dict[str, ImageBuilder] = {}
_OCR_BUILDERS: dict[str, OCRBuilder] = {}


def register_llm_provider(name: str, builder: LLMBuilder) -> None:
    _LLM_BUILDERS[name] = builder


def register_image_provider(name: str, builder: ImageBuilder) -> None:
    _IMAGE_BUILDERS[name] = builder


def register_ocr_provider(name: str, builder: OCRBuilder) -> None:
    _OCR_BUILDERS[name] = builder


def available_llm_providers() -> list[str]:
    return sorted(_LLM_BUILDERS)


def available_image_providers() -> list[str]:
    return sorted(_IMAGE_BUILDERS)


def available_ocr_providers() -> list[str]:
    return sorted(_OCR_BUILDERS)


# ----------------------------------------------------------------------
# 内置 Provider
# ----------------------------------------------------------------------
def _build_openai_compatible_llm(settings: Settings, http: httpx.AsyncClient) -> LLMClient:
    return OpenAICompatibleLLMClient(
        http=http,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        temperature=settings.llm_temperature,
    )


def _build_openai_compatible_image(settings: Settings, http: httpx.AsyncClient) -> ImageClient:
    return OpenAICompatibleImageClient(
        http=http,
        base_url=settings.image_api_base_url,
        api_key=settings.image_api_key,
        model=settings.image_model,
        images_dir=settings.images_dir,
        timeout_seconds=settings.image_timeout_seconds,
        max_retries=settings.image_max_retries,
    )


def _build_rapidocr(settings: Settings, http: httpx.AsyncClient) -> OCRClient:
    return RapidOCRClient(
        http=http,
        images_dir=settings.images_dir,
        min_confidence=settings.ocr_min_confidence,
    )


register_llm_provider("openai_compatible", _build_openai_compatible_llm)
register_llm_provider("demo", lambda settings, http: DemoLLMClient("provider=demo"))
register_image_provider("openai_compatible", _build_openai_compatible_image)
register_image_provider(
    "demo",
    lambda settings, http: DemoImageClient("provider=demo", images_dir=settings.images_dir),
)
register_ocr_provider("rapidocr", _build_rapidocr)
register_ocr_provider("none", lambda settings, http: NullOCRClient("显式指定 ocr_backend=none"))


# ----------------------------------------------------------------------
# 对外构造入口
# ----------------------------------------------------------------------
def build_llm_client(settings: Settings, http: httpx.AsyncClient) -> LLMClient:
    """按配置构造 LLM 客户端。

    未配置密钥或开启 DEMO_MODE 时**自动降级**为演示实现，
    而不是抛错——这是让「没有 Key 也能完整演示」成立的关键。
    """
    if settings.llm_provider == "demo":
        return DemoLLMClient("显式指定 demo provider")
    if not settings.llm_enabled:
        reason = "DEMO_MODE=true" if settings.demo_mode else "未配置 LLM_API_KEY"
        return DemoLLMClient(reason)

    builder = _LLM_BUILDERS.get(settings.llm_provider)
    if builder is None:
        raise ConfigurationError(
            f"未注册的 LLM provider：{settings.llm_provider!r}；"
            f"可选值：{available_llm_providers()}"
        )
    return builder(settings, http)


def build_image_client(settings: Settings, http: httpx.AsyncClient) -> ImageClient:
    """按配置构造图像客户端；条件不足时降级为内置占位图。"""
    if settings.image_provider == "demo":
        return DemoImageClient("显式指定 demo provider", images_dir=settings.images_dir)
    if not settings.image_enabled:
        reason = "DEMO_MODE=true" if settings.demo_mode else "未配置完整图像接口参数"
        return DemoImageClient(reason, images_dir=settings.images_dir)

    builder = _IMAGE_BUILDERS.get(settings.image_provider)
    if builder is None:
        raise ConfigurationError(
            f"未注册的图像 provider：{settings.image_provider!r}；"
            f"可选值：{available_image_providers()}"
        )
    return builder(settings, http)


def build_ocr_client(settings: Settings, http: httpx.AsyncClient) -> OCRClient:
    """按配置构造 OCR 客户端。

    与 LLM / 图像不同，OCR **没有远程实现可以退化**：它要么本机装了
    rapidocr，要么就没有。所以这里的降级不是「换个实现假装能用」，
    而是返回 `NullOCRClient` 明确回报不可用——这样图文评审这块会
    如实标记为「未评」，而不是给出一堆 0 分让人误以为图片很差。
    """
    if not settings.vision_review_enabled:
        return NullOCRClient("图文评审已关闭（VISION_REVIEW_ENABLED=false）")

    name = "rapidocr" if settings.ocr_backend == "auto" else settings.ocr_backend
    builder = _OCR_BUILDERS.get(name)
    if builder is None:
        raise ConfigurationError(
            f"未注册的 OCR 后端：{settings.ocr_backend!r}；"
            f"可选值：{available_ocr_providers()}"
        )
    client = builder(settings, http)
    if name == "rapidocr" and not client.available:
        return NullOCRClient(_MISSING_OCR_HINT)
    return client


__all__ = [
    "ImageBuilder",
    "LLMBuilder",
    "OCRBuilder",
    "available_image_providers",
    "available_llm_providers",
    "available_ocr_providers",
    "build_image_client",
    "build_llm_client",
    "build_ocr_client",
    "register_image_provider",
    "register_llm_provider",
    "register_ocr_provider",
]

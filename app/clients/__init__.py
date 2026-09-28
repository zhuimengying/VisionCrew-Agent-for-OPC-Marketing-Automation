"""模型调用层。

- `base`       外部依赖的协议定义
- `llm`        文本模型实现（含演示实现）
- `image`      图像生成实现（含演示实现）
- `http_retry` 共享的重试/退避逻辑
- `factory`    Provider 注册与选择
"""

from app.clients.base import ImageClient, LLMClient
from app.clients.factory import (
    available_image_providers,
    available_llm_providers,
    build_image_client,
    build_llm_client,
    register_image_provider,
    register_llm_provider,
)

__all__ = [
    "ImageClient",
    "LLMClient",
    "available_image_providers",
    "available_llm_providers",
    "build_image_client",
    "build_llm_client",
    "register_image_provider",
    "register_llm_provider",
]

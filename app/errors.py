"""异常层次。

为什么要自定义异常：调用方需要区分「可预期失败」和「程序 bug」。
可预期失败（模型超时、返回非法 JSON、图片接口 5xx）应当被降级处理，
而不是把 500 抛给前端；真正的 bug 则应该原样暴露出来方便定位。

所有异常都继承 VisionCrewError，API 层只针对它注册处理器。
"""

from __future__ import annotations


class VisionCrewError(Exception):
    """本项目所有可预期异常的基类。"""


class ConfigurationError(VisionCrewError):
    """配置缺失或自相矛盾，例如指定了未注册的 provider。"""


class ClientError(VisionCrewError):
    """外部模型调用相关错误的基类。"""


class LLMError(ClientError):
    """LLM 调用失败（网络、超时、鉴权、5xx）。"""


class LLMResponseError(LLMError):
    """LLM 通了，但返回内容无法解析成期望的 JSON 对象。"""


class ImageGenerationError(ClientError):
    """图像生成失败。"""


class AgentError(VisionCrewError):
    """Agent 执行前置条件不满足（例如缺上一步的产物）。"""


class StorageError(VisionCrewError):
    """持久化失败。"""

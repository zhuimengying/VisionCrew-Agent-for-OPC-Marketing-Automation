"""LLM 客户端实现（OpenAI 兼容 /chat/completions）。"""

from __future__ import annotations

from typing import Any

import httpx

from app.clients.http_retry import post_with_retry
from app.errors import LLMError, LLMResponseError
from app.logging_setup import get_logger
from app.models.parsing import extract_json_object

logger = get_logger(__name__)


def _extract_message_text(payload: Any) -> str:
    """从 Chat Completions 响应里取出正文。

    兼容两种 content 形态：字符串，以及 multimodal 的「分片数组」。
    原实现直接 `["choices"][0]["message"]["content"]`，任何一个环节缺失
    都会抛出难懂的 KeyError/TypeError。
    """
    if not isinstance(payload, dict):
        raise LLMResponseError("LLM 响应不是 JSON 对象")

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMResponseError("LLM 响应缺少 choices 数组")

    first = choices[0]
    if not isinstance(first, dict):
        raise LLMResponseError("LLM 响应的 choices[0] 不是对象")

    message = first.get("message")
    if not isinstance(message, dict):
        raise LLMResponseError("LLM 响应的 choices[0].message 缺失")

    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    if isinstance(content, list):
        parts = [
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        ]
        joined = "".join(parts)
        if joined.strip():
            return joined

    raise LLMResponseError("LLM 响应中没有可用的文本内容")


class OpenAICompatibleLLMClient:
    """调用 OpenAI 兼容的 Chat Completions 接口并强制解析为 JSON 对象。

    HTTP 连接池由外部传入（容器持有），因为每次请求新建 AsyncClient
    会丢掉连接复用，在多 Agent 串行流程里代价明显。
    """

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        temperature: float = 0.7,
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._temperature = temperature

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        # fallback 在这里用不到：真实实现失败时抛异常，由 Agent 决定降级。
        del fallback

        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self._temperature,
            "response_format": {"type": "json_object"},
        }
        response = await post_with_retry(
            self._http,
            f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            payload=payload,
            timeout=self._timeout,
            max_retries=self._max_retries,
            error_cls=LLMError,
            label="LLM",
        )

        try:
            body = response.json()
        except ValueError as exc:
            raise LLMResponseError(f"LLM 响应不是合法 JSON：{exc}") from exc

        text = _extract_message_text(body)
        try:
            return extract_json_object(text)
        except ValueError as exc:
            # 把原始文本截断后带进日志，方便定位是哪次生成出的问题
            logger.warning("LLM 输出无法解析为 JSON 对象，前 200 字：%s", text[:200])
            raise LLMResponseError(str(exc)) from exc

    async def aclose(self) -> None:
        return None


class DemoLLMClient:
    """不访问网络，始终返回调用方提供的兜底数据。"""

    def __init__(self, reason: str = "") -> None:
        self.reason = reason

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        del system, user
        # 返回浅拷贝，避免调用方就地修改污染兜底模板
        return dict(fallback)

    async def aclose(self) -> None:
        return None


__all__ = ["DemoLLMClient", "OpenAICompatibleLLMClient"]

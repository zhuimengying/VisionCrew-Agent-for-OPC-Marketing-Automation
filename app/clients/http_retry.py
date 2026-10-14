"""带重试的 HTTP POST。

LLM 和图像接口的重试策略完全一样（可重试状态码、指数退避、超时处理），
所以抽成一份共享实现，避免两处各写一遍再各自跑偏。

错误类型通过 `error_cls` 注入，调用方仍能抛出自己的语义化异常。
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx

from app.errors import ClientError
from app.logging_setup import get_logger

logger = get_logger(__name__)

#: 这些状态码值得重试：限流、超时类、服务端临时故障。
#:
#: 刻意**不含**：
#: - 400/401/403/404 —— 重试改变不了鉴权或参数错误；
#: - 409 Conflict —— 同一份请求重发还是冲突，和上面属于同一类
#:   （原来把 409 列进了可重试，与本条理由自相矛盾）；
#: 否则只会让用户多等几个退避周期才看到同一个错误。
RETRYABLE_STATUS: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

_BASE_DELAY_SECONDS = 0.5
_MAX_DELAY_SECONDS = 8.0


def backoff_delay(attempt: int) -> float:
    """指数退避 + 抖动，避免多个并发请求同时重试形成尖峰。"""
    exponential = min(_BASE_DELAY_SECONDS * (2**attempt), _MAX_DELAY_SECONDS)
    return exponential + random.uniform(0, _BASE_DELAY_SECONDS * 0.5)


def _snippet(response: httpx.Response, limit: int = 200) -> str:
    try:
        text = response.text
    except Exception:  # pragma: no cover - 仅在响应体不可读时触发
        return "<响应体不可读>"
    return " ".join(text.split())[:limit]


async def post_with_retry(
    http: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float,
    max_retries: int,
    error_cls: type[ClientError],
    label: str,
) -> httpx.Response:
    """POST 并在可恢复错误上重试，最终失败抛出 `error_cls`。

    :param max_retries: 额外重试次数，总尝试次数为 max_retries + 1
    """
    attempts = max(0, max_retries) + 1
    last_error: ClientError | None = None

    for attempt in range(attempts):
        try:
            response = await http.post(url, headers=headers, json=payload, timeout=timeout)
        except httpx.TimeoutException:
            last_error = error_cls(f"{label} 请求超时（{timeout:g}s）")
        except httpx.TransportError as exc:
            last_error = error_cls(f"{label} 网络错误：{exc}")
        else:
            if response.is_success:
                return response
            if response.status_code in RETRYABLE_STATUS and attempt < attempts - 1:
                last_error = error_cls(
                    f"{label} 返回可重试状态 {response.status_code}：{_snippet(response)}"
                )
            else:
                # 不可重试（鉴权/参数错误），或已经是最后一次尝试
                raise error_cls(
                    f"{label} 调用失败：HTTP {response.status_code} {_snippet(response)}"
                )

        if attempt < attempts - 1:
            delay = backoff_delay(attempt)
            logger.warning(
                "%s 第 %d/%d 次尝试失败，%.2fs 后重试：%s",
                label,
                attempt + 1,
                attempts,
                delay,
                last_error,
            )
            await asyncio.sleep(delay)

    raise last_error or error_cls(f"{label} 调用失败")


__all__ = ["RETRYABLE_STATUS", "backoff_delay", "post_with_retry"]

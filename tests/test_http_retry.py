"""重试策略的测试。

这块逻辑此前**完全没有测试** —— 而它决定了「什么错误值得再试一次」，
判断错了要么让用户白等几个退避周期，要么把本可恢复的失败直接丢掉。
"""

from __future__ import annotations

import httpx
import pytest

from app.clients import http_retry
from app.clients.http_retry import RETRYABLE_STATUS, backoff_delay, post_with_retry
from app.errors import LLMError


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """退避等待对逻辑没有意义，去掉它让测试快起来。"""
    monkeypatch.setattr(http_retry, "backoff_delay", lambda attempt: 0.0)


class Recorder:
    """记录被调用了几次，用来断言「有没有重试」。"""

    def __init__(self, status: int) -> None:
        self.status = status
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(self.status, text=f"status {self.status}")


async def call(recorder: Recorder, *, max_retries: int = 2) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.MockTransport(recorder.handler)) as http:
        return await post_with_retry(
            http,
            "https://example.test/v1/chat",
            headers={"Authorization": "Bearer x"},
            payload={"model": "m"},
            timeout=1.0,
            max_retries=max_retries,
            error_cls=LLMError,
            label="LLM",
        )


class TestRetryableSet:
    def test_conflict_is_not_retryable(self) -> None:
        """409 曾被列为可重试，与本模块自己写的理由矛盾。

        同一份请求重发还是冲突，重试只会让用户多等几个退避周期才看到同一个错误。
        """
        assert 409 not in RETRYABLE_STATUS

    @pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 504])
    def test_transient_statuses_are_retryable(self, status: int) -> None:
        assert status in RETRYABLE_STATUS

    @pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422])
    def test_client_side_errors_are_not_retryable(self, status: int) -> None:
        assert status not in RETRYABLE_STATUS


class TestRetryBehaviour:
    async def test_success_returns_without_retry(self) -> None:
        recorder = Recorder(200)
        response = await call(recorder)
        assert response.status_code == 200
        assert recorder.calls == 1

    async def test_retryable_status_is_retried_then_raises(self) -> None:
        recorder = Recorder(503)
        with pytest.raises(LLMError):
            await call(recorder, max_retries=2)
        assert recorder.calls == 3        # 1 次原始 + 2 次重试

    async def test_non_retryable_status_fails_immediately(self) -> None:
        recorder = Recorder(401)
        with pytest.raises(LLMError, match="HTTP 401"):
            await call(recorder, max_retries=2)
        assert recorder.calls == 1        # 重试改变不了鉴权错误

    async def test_conflict_is_not_retried(self) -> None:
        """回归：409 必须一次就失败，不能重试。"""
        recorder = Recorder(409)
        with pytest.raises(LLMError, match="HTTP 409"):
            await call(recorder, max_retries=3)
        assert recorder.calls == 1

    async def test_max_retries_zero_means_single_attempt(self) -> None:
        recorder = Recorder(503)
        with pytest.raises(LLMError):
            await call(recorder, max_retries=0)
        assert recorder.calls == 1

    async def test_transport_error_is_retried(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            raise httpx.ConnectError("boom", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(LLMError, match="网络错误"):
                await post_with_retry(
                    http, "https://example.test/x",
                    headers={}, payload={}, timeout=1.0, max_retries=1,
                    error_cls=LLMError, label="LLM",
                )
        assert calls["n"] == 2

    async def test_timeout_is_retried(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            raise httpx.ReadTimeout("slow", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(LLMError, match="超时"):
                await post_with_retry(
                    http, "https://example.test/x",
                    headers={}, payload={}, timeout=1.0, max_retries=1,
                    error_cls=LLMError, label="LLM",
                )
        assert calls["n"] == 2

    async def test_error_message_includes_response_snippet(self) -> None:
        recorder = Recorder(400)
        with pytest.raises(LLMError, match="status 400"):
            await call(recorder)


class TestBackoff:
    def test_delay_grows_and_is_capped(self) -> None:
        assert backoff_delay(0) < backoff_delay(3)
        assert backoff_delay(50) <= http_retry._MAX_DELAY_SECONDS + 0.25

    def test_delay_is_never_negative(self) -> None:
        assert all(backoff_delay(i) > 0 for i in range(10))

    def test_delay_has_jitter(self) -> None:
        """抖动是为了避免并发请求同时重试形成尖峰，不能退化成定值。"""
        assert len({round(backoff_delay(2), 6) for _ in range(20)}) > 1

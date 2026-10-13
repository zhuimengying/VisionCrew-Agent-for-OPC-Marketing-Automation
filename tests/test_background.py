"""后台执行器的测试。

三条都是 `asyncio.create_task()` 裸用的真实坑：
引用被 GC、并发无上限、异常没有出口。
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from app.pipeline.background import BackgroundRunner


async def test_runs_the_operation() -> None:
    runner = BackgroundRunner()
    done: list[str] = []

    async def job() -> None:
        done.append("ok")

    runner.spawn("job", job)
    await runner.drain()

    assert done == ["ok"]
    assert runner.pending == 0


async def test_holds_a_strong_reference_while_running() -> None:
    """回归：不保存引用时，事件循环只持弱引用，任务可能执行中被 GC。"""
    runner = BackgroundRunner()
    started = asyncio.Event()
    release = asyncio.Event()

    async def job() -> None:
        started.set()
        await release.wait()

    runner.spawn("job", job)
    await started.wait()

    assert runner.pending == 1, "任务在运行期间没有被持有"

    release.set()
    await runner.drain()
    assert runner.pending == 0, "任务结束后引用没有释放，会越积越多"


async def test_caps_concurrency() -> None:
    """没有上限时，连点几下就能打满线程池与外部接口配额。"""
    runner = BackgroundRunner(max_concurrent=2)
    active = 0
    peak = 0

    async def job() -> None:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1

    for index in range(6):
        runner.spawn(f"job{index}", job)

    await runner.drain()

    assert peak == 2, f"并发峰值 {peak}，上限没有生效"
    assert runner.max_concurrent == 2


async def test_swallows_exception_and_logs_it(caplog: pytest.LogCaptureFixture) -> None:
    """后台任务的异常必须就地消费掉，否则会变成 never-retrieved 日志。"""
    runner = BackgroundRunner()
    finished: list[str] = []

    async def boom() -> None:
        raise RuntimeError("流水线炸了")

    async def after() -> None:
        finished.append("after")

    with caplog.at_level(logging.ERROR, logger="app.pipeline.background"):
        runner.spawn("boom", boom)
        await runner.drain()
        # 一个任务炸掉不该影响后续任务
        runner.spawn("after", after)
        await runner.drain()

    assert finished == ["after"]
    assert any("流水线炸了" in record.message or "未处理异常" in record.message for record in caplog.records)
    assert runner.pending == 0


async def test_cancellation_is_not_swallowed() -> None:
    """CancelledError 要原样抛出，否则关闭流程会以为自己等到了收尾。"""
    runner = BackgroundRunner(shutdown_timeout=0.01)
    started = asyncio.Event()

    async def job() -> None:
        started.set()
        await asyncio.sleep(10)

    runner.spawn("slow", job)
    await started.wait()

    await runner.aclose()  # 超时后应取消它

    assert runner.pending == 0


async def test_aclose_waits_for_finishing_jobs() -> None:
    runner = BackgroundRunner()
    done: list[str] = []

    async def job() -> None:
        await asyncio.sleep(0.01)
        done.append("done")

    runner.spawn("job", job)
    await runner.aclose()

    assert done == ["done"]


async def test_aclose_is_safe_with_nothing_pending() -> None:
    await BackgroundRunner().aclose()


async def test_rejects_new_work_after_close() -> None:
    """关闭后还接新任务，等于给一个正在拆的容器继续派活。"""
    runner = BackgroundRunner()
    await runner.aclose()

    async def job() -> None:
        return None

    with pytest.raises(RuntimeError, match="已关闭"):
        runner.spawn("late", job)

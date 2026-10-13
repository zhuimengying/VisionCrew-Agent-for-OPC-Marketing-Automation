"""受控的后台执行器。

`asyncio.create_task()` 直接裸用有三个坑，这个类把它们一次收干净：

1. **引用必须自己留。** 事件循环对任务只持**弱引用**（官方文档明确警告），
   不保存返回值的话，任务可能在执行到一半时被垃圾回收 —— 表现为「偶发地
   某些异步生成永远停在 running」。
2. **没有并发上限。** 每个异步请求都会启动一整条流水线（5 次 LLM +
   N 次图像生成 + OCR），连点几下就能打满线程池和外部接口配额。
3. **异常没有出口。** 裸 create_task 抛出的异常只会变成一条
   "Task exception was never retrieved" 日志，既没有任务上下文，
   也无法在接口上观测到。

放在 pipeline 层而不是 api 层：它是「怎么跑一条流水线」的编排关注点，
路由只负责声明「要跑什么」。
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from app.logging_setup import get_logger


class BackgroundRunner:
    """带并发上限与异常观测的后台任务执行器。"""

    def __init__(self, *, max_concurrent: int = 2, shutdown_timeout: float = 30.0) -> None:
        self._max_concurrent = max(1, max_concurrent)
        self._semaphore = asyncio.Semaphore(self._max_concurrent)
        #: 持有强引用，任务结束前绝不从集合里移除
        self._running: set[asyncio.Task[Any]] = set()
        self._shutdown_timeout = shutdown_timeout
        self._closed = False
        self._logger = get_logger(__name__)

    @property
    def max_concurrent(self) -> int:
        return self._max_concurrent

    @property
    def pending(self) -> int:
        return len(self._running)

    def spawn(self, label: str, operation: Callable[[], Awaitable[Any]]) -> asyncio.Task[Any]:
        """把 `operation()` 排进后台执行，返回创建出的任务。

        参数是**工厂函数**而不是协程对象，这是刻意的：先收协程的话，
        一旦这里拒绝执行（已关闭 / create_task 失败），那个协程就永远
        没人 await，会留下 "coroutine was never awaited" 警告 ——
        正是本类要消灭的那类问题。收工厂则协程只在确定要跑时才产生。

        :param label: 日志里用于定位的任务标识
        :param operation: 无参函数，返回待执行的协程
        """
        if self._closed:
            raise RuntimeError("BackgroundRunner 已关闭，不能再提交任务")

        coroutine = operation()
        try:
            task = asyncio.create_task(self._guarded(label, coroutine), name=label)
        except BaseException:
            # 任务没能建起来就别把协程留在那，显式关掉
            coroutine.close()
            raise
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        return task

    async def _guarded(self, label: str, operation: Awaitable[Any]) -> None:
        """串行闸门 + 兜底日志。

        异常在这里被**取走**（而不是任其留在任务对象上），
        所以不会出现 "Task exception was never retrieved"。
        """
        try:
            async with self._semaphore:
                await operation
        except asyncio.CancelledError:
            self._logger.info("后台任务被取消：%s", label)
            raise
        except Exception:  # noqa: BLE001 - 后台任务的异常必须就地消费掉
            self._logger.exception("后台任务未处理异常：%s", label)

    async def drain(self) -> None:
        """等待当前已提交的任务全部结束（不取消）。"""
        pending = list(self._running)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def aclose(self) -> None:
        """收尾：先等在跑的，超时后取消，避免关闭时留下悬挂任务。"""
        self._closed = True
        pending = list(self._running)
        if not pending:
            return

        _, still_running = await asyncio.wait(pending, timeout=self._shutdown_timeout)
        if still_running:
            self._logger.warning(
                "关闭超时，取消 %d 个仍在运行的后台任务", len(still_running)
            )
            for task in still_running:
                task.cancel()
            await asyncio.gather(*still_running, return_exceptions=True)


__all__ = ["BackgroundRunner"]

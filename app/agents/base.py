"""Agent 基类。

统一了三件事，因此每个具体 Agent 只需要写「兜底内容」和「提示词」：

1. **输入协议**：通过 `CampaignContext` 拿数据，不再有一长串位置参数；
2. **输出协议**：声明 `output_model`，模型返回值经 `coerce_partial` 容错校验；
3. **降级协议**：模型调用失败不让请求崩掉，而是回退到 `fallback()` 产物，
   并在上下文里留下 warning，让前端和日志都能看到。

新增一个 Agent 的步骤：继承 BaseAgent、填 4 个类属性、实现 2 个方法、
在编排器里加一行。不需要改任何既有 Agent 的文件。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import time
from dataclasses import dataclass
from typing import ClassVar, Generic, TypeVar, cast

from pydantic import BaseModel

from app.clients.base import LLMClient
from app.errors import ClientError, ConfigurationError, VisionCrewError
from app.logging_setup import get_logger
from app.models.context import CampaignContext
from app.models.parsing import coerce_partial

TOutput = TypeVar("TOutput", bound=BaseModel)


@dataclass
class AgentOutcome(Generic[TOutput]):
    """一次 Agent 执行的结果。"""

    output: TOutput
    #: 是否因为调用失败而使用了兜底内容
    degraded: bool = False
    error: str | None = None
    elapsed_ms: int = 0


class BaseAgent(ABC, Generic[TOutput]):
    #: 机器名，用作步骤标识（英文小写）
    name: ClassVar[str] = ""
    #: 展示名（中文），前端直接显示
    title: ClassVar[str] = ""
    #: 系统提示词
    system_prompt: ClassVar[str] = ""
    #: 输出契约模型
    output_model: ClassVar[type[BaseModel]]

    def __init__(self, llm: LLMClient) -> None:
        if not self.name or not self.title:
            raise ConfigurationError(f"{type(self).__name__} 必须定义 name 与 title")
        self._llm = llm
        self._logger = get_logger(f"app.agents.{self.name}")

    # ------------------------------------------------------------------
    # 子类实现
    # ------------------------------------------------------------------
    @abstractmethod
    def fallback(self, ctx: CampaignContext) -> TOutput:
        """模型不可用或返回不可用内容时的兜底产物。

        必须基于 `ctx.request` 生成与用户输入相关的内容，而不是一段静态文案——
        否则演示模式下所有产品的输出会完全一样。
        """

    @abstractmethod
    def build_user_prompt(self, ctx: CampaignContext) -> str:
        """组装本次调用的用户提示词。"""

    # ------------------------------------------------------------------
    # 统一执行流程
    # ------------------------------------------------------------------
    async def run(self, ctx: CampaignContext) -> AgentOutcome[TOutput]:
        started = time.perf_counter()
        fallback = self.fallback(ctx)
        try:
            raw = await self._llm.complete_json(
                system=self.system_prompt,
                user=self.build_user_prompt(ctx),
                fallback=fallback.model_dump(),
            )
        except ClientError as exc:
            # 外部依赖失败：可预期，降级 + 告警，流程继续。
            return self._degrade(ctx, fallback, str(exc), started)
        except VisionCrewError:
            # 其余本项目异常（AgentError 等）表示**接线或前置条件错误**，
            # 属于代码 bug。若也降级，就会把 bug 伪装成「外部服务故障」，
            # 掩盖真正的问题，所以原样抛出。
            raise
        except Exception as exc:  # pragma: no cover - 兜底，防止未知错误中断整条流水线
            self._logger.exception("Agent %s 出现未预期错误", self.name)
            return self._degrade(ctx, fallback, f"{type(exc).__name__}: {exc}", started)

        output = cast(
            TOutput,
            coerce_partial(self.output_model, raw, fallback, context=self.name),
        )
        return AgentOutcome(output=output, elapsed_ms=_elapsed_ms(started))

    def _degrade(
        self,
        ctx: CampaignContext,
        fallback: TOutput,
        reason: str,
        started: float,
    ) -> AgentOutcome[TOutput]:
        message = f"{self.title} 调用模型失败，已使用兜底内容：{reason}"
        ctx.warn(message)
        self._logger.warning(message)
        return AgentOutcome(
            output=fallback,
            degraded=True,
            error=reason,
            elapsed_ms=_elapsed_ms(started),
        )


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


__all__ = ["AgentOutcome", "BaseAgent", "TOutput"]

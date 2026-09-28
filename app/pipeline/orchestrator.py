"""编排器：驱动 Agent 顺序执行并合成素材。

刻意保持「薄」——它只做三件事：按顺序跑、记录每一步、汇总结果。
任何业务判断（怎么降级、怎么取提示词）都在 Agent 或 Composer 里，
所以调整顺序或增删 Agent 不会牵动其他逻辑。

`run()` 的签名收敛成一个入参一个返回值，API 层因此不需要知道流水线细节。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TypeVar

from app.agents.base import BaseAgent
from app.agents.copywriter import CopywriterAgent
from app.agents.optimizer import OptimizerAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.strategy import StrategyAgent
from app.agents.visual import VisualAgent
from app.logging_setup import get_logger
from app.models.agents import ReviewOutput
from app.models.assets import PlatformAsset
from app.models.campaign import AgentStep, CampaignRequest
from app.models.context import CampaignContext
from app.pipeline.composer import AssetComposer

TOutput = TypeVar("TOutput")


@dataclass(slots=True)
class CampaignResult:
    steps: list[AgentStep] = field(default_factory=list)
    assets: dict[str, PlatformAsset] = field(default_factory=dict)
    review: ReviewOutput = field(default_factory=ReviewOutput)
    warnings: list[str] = field(default_factory=list)
    duration_ms: int = 0


class CampaignOrchestrator:
    def __init__(
        self,
        *,
        strategy: StrategyAgent,
        copywriter: CopywriterAgent,
        visual: VisualAgent,
        reviewer: ReviewerAgent,
        optimizer: OptimizerAgent,
        composer: AssetComposer,
    ) -> None:
        self._strategy = strategy
        self._copywriter = copywriter
        self._visual = visual
        self._reviewer = reviewer
        self._optimizer = optimizer
        self._composer = composer
        self._logger = get_logger(__name__)

    async def run(self, request: CampaignRequest) -> CampaignResult:
        started = time.perf_counter()
        ctx = CampaignContext(request=request)
        steps: list[AgentStep] = []

        # 显式赋值而不是遍历通用列表：每一步的产物落在哪个字段是类型明确的，
        # 新增 Agent 时编译器（和读者）都能立刻看出接线位置。
        ctx.strategy = await self._run_step(self._strategy, ctx, steps)
        ctx.copy = await self._run_step(self._copywriter, ctx, steps)
        ctx.visual = await self._run_step(self._visual, ctx, steps)
        ctx.review = await self._run_step(self._reviewer, ctx, steps)
        ctx.optimization = await self._run_step(self._optimizer, ctx, steps)

        assets = await self._composer.compose(ctx)

        duration_ms = int((time.perf_counter() - started) * 1000)
        self._logger.info(
            "活动生成完成：%s，平台 %d 个，耗时 %dms，降级提示 %d 条",
            request.product_name,
            len(assets),
            duration_ms,
            len(ctx.warnings),
        )

        return CampaignResult(
            steps=steps,
            assets=assets,
            review=ctx.review or ReviewOutput(),
            warnings=list(ctx.warnings),
            duration_ms=duration_ms,
        )

    async def _run_step(
        self,
        agent: BaseAgent[TOutput],
        ctx: CampaignContext,
        steps: list[AgentStep],
    ) -> TOutput:
        outcome = await agent.run(ctx)
        steps.append(
            AgentStep(
                agent=agent.name,
                title=agent.title,
                output=outcome.output.model_dump(),
                degraded=outcome.degraded,
                error=outcome.error,
            )
        )
        return outcome.output


__all__ = ["CampaignOrchestrator", "CampaignResult"]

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
from app.models.agents import MarketingPlan, ReviewOutput
from app.models.assets import PlatformAsset
from app.models.brand import BrandConsistency
from app.models.campaign import AgentStep, CampaignRequest
from app.models.context import CampaignContext
from app.models.vision import VisionReview
from app.pipeline.brand_review import BrandReviewer
from app.pipeline.composer import AssetComposer
from app.pipeline.vision_review import VisionReviewer

TOutput = TypeVar("TOutput")


@dataclass(slots=True)
class CampaignResult:
    steps: list[AgentStep] = field(default_factory=list)
    assets: dict[str, PlatformAsset] = field(default_factory=dict)
    marketing_plan: MarketingPlan = field(default_factory=MarketingPlan)
    review: ReviewOutput = field(default_factory=ReviewOutput)
    #: V0.3 的图文评审结果（可读性 + 一致性）。未启用时是空报告。
    vision: VisionReview = field(default_factory=VisionReview)
    #: V0.4 的品牌一致性评分（禁用词 / 偏好词 / 品牌色）。未启用时是空报告。
    brand: BrandConsistency = field(default_factory=BrandConsistency)
    warnings: list[str] = field(default_factory=list)
    duration_ms: int = 0
    iteration_count: int = 0
    selected_iteration: int = 0
    iteration_history: list[dict[str, object]] = field(default_factory=list)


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
        vision_reviewer: VisionReviewer | None = None,
        brand_reviewer: BrandReviewer | None = None,
        optimization_enabled: bool = True,
        optimization_score_threshold: int = 75,
        optimization_max_iterations: int = 1,
    ) -> None:
        self._strategy = strategy
        self._copywriter = copywriter
        self._visual = visual
        self._reviewer = reviewer
        self._optimizer = optimizer
        self._composer = composer
        # 可选依赖：不传就完全跳过图文评审，老测试与老用法不受影响
        self._vision_reviewer = vision_reviewer
        self._brand_reviewer = brand_reviewer
        self._optimization_enabled = optimization_enabled
        self._optimization_score_threshold = optimization_score_threshold
        self._optimization_max_iterations = max(0, optimization_max_iterations)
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

        optimization = ctx.optimization
        ctx.optimization = None
        assets = await self._composer.compose(ctx)
        ctx.optimization = optimization
        selected_review = ctx.review or ReviewOutput()
        initial_snapshot = self._snapshot(
            iteration=0,
            review=selected_review,
            ctx=ctx,
            assets=assets,
            selected=True,
        )
        iteration_history: list[dict[str, object]] = [
            initial_snapshot
        ]
        iteration_count = 0
        selected_iteration = 0

        # 仅在初始评分低于阈值时重跑一次生成链路，避免演示模式无谓增加调用。
        if (
            self._optimization_enabled
            and self._optimization_max_iterations > 0
            and ctx.review is not None
            and ctx.review.overall_score < self._optimization_score_threshold
        ):
            previous_review = selected_review
            previous_score = previous_review.overall_score
            ctx.copy = await self._run_step(self._copywriter, ctx, steps)
            ctx.visual = await self._run_step(self._visual, ctx, steps)
            # 将优化 Agent 的结果显式注入候选视觉方案，确保第二轮不是重复生成。
            if ctx.optimization is not None and ctx.optimization.optimized_prompt.strip():
                ctx.visual = ctx.visual.model_copy(
                    update={"image_prompt": ctx.optimization.optimized_prompt.strip()}
                )
            ctx.review = await self._run_step(self._reviewer, ctx, steps)
            candidate_assets = await self._composer.compose(ctx)
            candidate_review = ctx.review
            candidate_score = candidate_review.overall_score
            iteration_count = 1
            selected_iteration = 1 if candidate_score > previous_score else 0
            if selected_iteration:
                assets = candidate_assets
                selected_review = ctx.review
            else:
                ctx.review = previous_review
            candidate_snapshot = self._snapshot(
                iteration=1,
                review=candidate_review,
                ctx=ctx,
                assets=candidate_assets,
                selected=selected_iteration == 1,
            )
            if selected_iteration == 0:
                initial_snapshot["selected"] = True
            iteration_history = [
                initial_snapshot,
                candidate_snapshot,
            ]

        # 图文评审放在最后：此时 assets 已是最终选定的那一版，所以只评一次。
        # 它不参与迭代选择——迭代比的是文本方案分，而字号/对比度这类问题
        # 改文案也未必修得好，把它拉进选择标准只会让迭代结果难以解释。
        vision = VisionReview()
        if self._vision_reviewer is not None:
            vision = await self._vision_reviewer.review(ctx, assets)

        # 品牌一致性评分同样放在最后，评的也是最终选定的这一版产出。
        # 它读文案（禁用词/偏好词）与像素（品牌色），不调模型。
        brand = BrandConsistency()
        if self._brand_reviewer is not None:
            brand = await self._brand_reviewer.review(ctx, assets)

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
            marketing_plan=ctx.strategy.marketing_plan if ctx.strategy else MarketingPlan(),
            review=selected_review,
            vision=vision,
            brand=brand,
            warnings=list(ctx.warnings),
            duration_ms=duration_ms,
            iteration_count=iteration_count,
            selected_iteration=selected_iteration,
            iteration_history=iteration_history,
        )

    @staticmethod
    def _snapshot(
        *,
        iteration: int,
        review: ReviewOutput,
        ctx: CampaignContext,
        assets: dict[str, PlatformAsset],
        selected: bool,
    ) -> dict[str, object]:
        """保存可读的版本摘要，避免历史记录只能看到一个最终分数。"""
        return {
            "iteration": iteration,
            "score": review.overall_score,
            "selected": selected,
            "headline": ctx.copy.headline if ctx.copy else "",
            "visual_prompt": ctx.visual.image_prompt if ctx.visual else "",
            "platforms": list(assets),
        }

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
                elapsed_ms=outcome.elapsed_ms,
            )
        )
        return outcome.output


__all__ = ["CampaignOrchestrator", "CampaignResult"]

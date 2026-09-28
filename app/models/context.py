"""流水线上下文：Agent 之间传递状态的唯一载体。

原实现里 Agent 之间靠「上一层的结果作为参数一个个往下传」，
`_optimizer_agent` 因此有 5 个入参，加一个 Agent 就要改所有签名。
改成上下文对象后：

- Agent 只声明自己需要什么（`ctx.require_strategy()`），拿到的是**类型化对象**；
- 新增或调整顺序不会波及无关 Agent 的函数签名；
- 缺前置产物时立即抛出 AgentError，而不是在深处 `KeyError`。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.errors import AgentError
from app.models.agents import (
    CopyOutput,
    OptimizationOutput,
    ReviewOutput,
    StrategyOutput,
    VisualOutput,
)
from app.models.campaign import CampaignRequest


@dataclass
class CampaignContext:
    request: CampaignRequest
    strategy: StrategyOutput | None = None
    copy: CopyOutput | None = None
    visual: VisualOutput | None = None
    review: ReviewOutput | None = None
    optimization: OptimizationOutput | None = None
    #: 累积降级/异常提示，最终随响应一起返回
    warnings: list[str] = field(default_factory=list)

    def _require(self, value: object | None, name: str, producer: str) -> None:
        if value is None:
            raise AgentError(f"缺少「{name}」，{producer} 必须先于当前步骤执行")

    def require_strategy(self) -> StrategyOutput:
        self._require(self.strategy, "营销策略", "策划 Agent")
        assert self.strategy is not None  # 供类型检查器收窄
        return self.strategy

    def require_copy(self) -> CopyOutput:
        self._require(self.copy, "营销文案", "文案 Agent")
        assert self.copy is not None
        return self.copy

    def require_visual(self) -> VisualOutput:
        self._require(self.visual, "视觉方案", "视觉 Agent")
        assert self.visual is not None
        return self.visual

    def require_review(self) -> ReviewOutput:
        self._require(self.review, "评审结果", "评审 Agent")
        assert self.review is not None
        return self.review

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)


__all__ = ["CampaignContext"]

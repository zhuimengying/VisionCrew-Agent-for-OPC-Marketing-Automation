"""各 Agent 的输出契约。

这是多人协作时最重要的一份文件：**每个 Agent 只依赖自己这个输出模型**。
只要这里的字段不变，任何人改自己 Agent 的内部实现都不会影响别人。

增加字段时请给默认值，保证旧记录仍可反序列化。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.parsing import Score, StrMap, StringList


class AudienceSegment(BaseModel):
    name: str = ""
    need: str = ""
    message: str = ""
    objection: str = ""
    response: str = ""


class FunnelStage(BaseModel):
    stage: str = ""
    channel: str = ""
    action: str = ""
    content: str = ""
    metric: str = ""


class ChannelPlan(BaseModel):
    platform: str = ""
    role: str = ""
    content_pillar: str = ""
    format: str = ""
    cadence: str = ""
    cta: str = ""
    publish_notes: str = ""


class ScheduleItem(BaseModel):
    period: str = ""
    objective: str = ""
    tasks: StringList = Field(default_factory=list)
    deliverables: StringList = Field(default_factory=list)
    owner: str = "待指定"


class BudgetAllocation(BaseModel):
    channel: str = ""
    amount: str = "待补充"
    rationale: str = ""


class KPI(BaseModel):
    name: str = ""
    definition: str = ""
    target: str = "待补充"
    measurement: str = ""


class MarketingPlan(BaseModel):
    status: str = "draft"
    positioning: str = ""
    objective: str = ""
    primary_conversion: str = ""
    target_audience: StringList = Field(default_factory=list)
    audience_segments: list[AudienceSegment] = Field(default_factory=list)
    selling_points: StringList = Field(default_factory=list)
    core_message: str = ""
    offer_strategy: str = "待确认；未提供促销信息时不得虚构折扣或权益"
    funnel: list[FunnelStage] = Field(default_factory=list)
    channels: list[ChannelPlan] = Field(default_factory=list)
    schedule: list[ScheduleItem] = Field(default_factory=list)
    campaign_period: str = "待补充"
    budget_total: str = "待补充"
    budget_allocations: list[BudgetAllocation] = Field(default_factory=list)
    kpis: list[KPI] = Field(default_factory=list)
    assumptions: StringList = Field(default_factory=list)
    risks: StringList = Field(default_factory=list)


class StrategyOutput(BaseModel):
    """策划 Agent 的产出。"""

    positioning: str = ""
    core_selling_points: StringList = Field(default_factory=list)
    content_angle: str = ""
    platform_strategy: StrMap = Field(default_factory=dict)
    marketing_plan: MarketingPlan = Field(default_factory=MarketingPlan)


class CopyOutput(BaseModel):
    """文案 Agent 的产出。"""

    headline: str = ""
    sub_headline: str = ""
    selling_copy: StringList = Field(default_factory=list)
    cta: str = "立即了解"
    platform_copy: StrMap = Field(default_factory=dict)


class VisualOutput(BaseModel):
    """视觉 Agent 的产出（扩散模型可用的提示词与版面约束）。"""

    image_prompt: str = ""
    negative_prompt: str = ""
    layout: str = ""
    style_keywords: StringList = Field(default_factory=list)


class ReviewOutput(BaseModel):
    """评审 Agent 的产出，同时作为对外返回的评分块。"""

    overall_score: Score = 0
    dimensions: dict[str, Score] = Field(default_factory=dict)
    strengths: StringList = Field(default_factory=list)
    risks: StringList = Field(default_factory=list)


class OptimizationOutput(BaseModel):
    """优化 Agent 的产出。"""

    optimized_actions: StringList = Field(default_factory=list)
    optimized_prompt: str = ""
    next_iteration_focus: str = ""


__all__ = [
    "AudienceSegment",
    "BudgetAllocation",
    "ChannelPlan",
    "CopyOutput",
    "FunnelStage",
    "KPI",
    "MarketingPlan",
    "OptimizationOutput",
    "ReviewOutput",
    "ScheduleItem",
    "StrategyOutput",
    "VisualOutput",
]

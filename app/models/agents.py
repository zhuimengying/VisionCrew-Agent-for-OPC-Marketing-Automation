"""各 Agent 的输出契约。

这是多人协作时最重要的一份文件：**每个 Agent 只依赖自己这个输出模型**。
只要这里的字段不变，任何人改自己 Agent 的内部实现都不会影响别人。

增加字段时请给默认值，保证旧记录仍可反序列化。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.parsing import Score, StrMap, StringList


class StrategyOutput(BaseModel):
    """策划 Agent 的产出。"""

    positioning: str = ""
    core_selling_points: StringList = Field(default_factory=list)
    content_angle: str = ""
    platform_strategy: StrMap = Field(default_factory=dict)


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
    "CopyOutput",
    "OptimizationOutput",
    "ReviewOutput",
    "StrategyOutput",
    "VisualOutput",
]

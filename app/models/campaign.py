"""对外 API 的请求/响应契约与持久化记录结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.agents import MarketingPlan, ReviewOutput
from app.models.assets import PlatformAsset
from app.models.brand import BrandConsistency
from app.models.vision import VisionReview


class BrandProfile(BaseModel):
    """可选品牌约束；所有字段有默认值以兼容旧请求与历史记录。"""

    name: str = ""
    description: str = ""
    colors: list[str] = Field(default_factory=list)
    forbidden_words: list[str] = Field(default_factory=list)
    preferred_words: list[str] = Field(default_factory=list)
    visual_style: str = ""
    logo_instruction: str = ""
    default_cta: str = ""


class CampaignRequest(BaseModel):
    product_name: str = Field(..., min_length=1, max_length=80)
    product_info: str = Field(..., min_length=5, max_length=1200)
    target_audience: str = Field(..., min_length=1, max_length=300)
    brand_tone: str = Field("专业、可信、有亲和力", max_length=200)
    platforms: list[str] = Field(
        default_factory=lambda: ["小红书", "抖音", "电商主图"],
        min_length=1,
    )
    goal: str = Field("提升转化", max_length=120)
    campaign_start: str = Field("", max_length=30)
    campaign_end: str = Field("", max_length=30)
    budget: str = Field("", max_length=80)
    currency: str = Field("人民币", max_length=20)
    product_price: str = Field("", max_length=80)
    max_cac: str = Field("", max_length=80)
    promotion_constraints: str = Field("", max_length=500)
    target_region: str = Field("", max_length=200)
    baseline: str = Field("", max_length=500)
    conversion_channel: str = Field("", max_length=200)
    primary_conversion: str = Field("", max_length=120)
    brand_profile: BrandProfile = Field(default_factory=BrandProfile)

    @field_validator("platforms", mode="after")
    @classmethod
    def _clean_platforms(cls, value: list[str]) -> list[str]:
        """去空白、去重（忽略大小写）、拒绝全空。

        只做「字符串级」清洗；把别名（小红书 / xiaohongshu）归一成同一平台
        是 platforms 注册表的职责，不在这里做，避免数据层依赖业务层。
        """
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            name = str(raw).strip()
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(name)
        if not cleaned:
            raise ValueError("platforms 至少需要指定一个平台")
        return cleaned


class AgentStep(BaseModel):
    """流水线中单个 Agent 的执行记录。"""

    agent: str
    title: str
    output: dict[str, Any] = Field(default_factory=dict)
    #: 该 Agent 是否因为调用失败而使用了兜底数据
    degraded: bool = False
    error: str | None = None
    elapsed_ms: int = 0


class CampaignSummary(BaseModel):
    """历史列表条目（轻量，不含 steps/assets）。"""

    id: str
    created_at: datetime
    product_name: str
    overall_score: int | None = None
    platforms: list[str] = Field(default_factory=list)


class CampaignResponse(BaseModel):
    """生成结果，同时也是落盘记录的结构。"""

    id: str
    #: 新记录的用户归属；旧记录缺失时保持 None，不自动分配
    owner_id: str | None = None
    created_at: datetime
    request: CampaignRequest
    steps: list[AgentStep] = Field(default_factory=list)
    final_assets: dict[str, PlatformAsset] = Field(default_factory=dict)
    #: 面向执行者的营销计划；默认值保证旧历史记录仍可读取。
    marketing_plan: MarketingPlan = Field(default_factory=MarketingPlan)
    #: 沿用原接口字段名 `score`，前端无需改动
    score: ReviewOutput = Field(default_factory=ReviewOutput)
    #: V0.3 的图文评审汇总（可读性 + 图文一致性）。
    #: 与 `score` 并列而不是合并进去：`score` 是模型给出的文本方案评分，
    #: 这里是 OCR 算出来的图片级评分，两者的来源和含义都不同，
    #: 合并会让「分数掉了」无法归因。
    vision: VisionReview = Field(default_factory=VisionReview)
    #: V0.4 的品牌一致性评分（禁用词 / 偏好词 / 品牌色）。
    #: 同样与 `score` 并列：它由规则与像素计算得出，不是模型给的评价。
    brand: BrandConsistency = Field(default_factory=BrandConsistency)
    #: 降级/异常等需要让使用者知道的情况
    warnings: list[str] = Field(default_factory=list)
    duration_ms: int = 0
    iteration_count: int = 0
    selected_iteration: int = 0
    iteration_history: list[dict[str, Any]] = Field(default_factory=list)

    def to_summary(self) -> CampaignSummary:
        return CampaignSummary(
            id=self.id,
            created_at=self.created_at,
            product_name=self.request.product_name,
            overall_score=self.score.overall_score,
            platforms=list(self.final_assets.keys()) or list(self.request.platforms),
        )


__all__ = [
    "AgentStep",
    "CampaignRequest",
    "CampaignResponse",
    "CampaignSummary",
]

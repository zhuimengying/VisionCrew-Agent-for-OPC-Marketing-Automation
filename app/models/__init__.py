"""数据模型统一出口。

**新增模型时记得同步这里**：这个文件曾经漏掉 `vision` 与 `brand` 两个模块的
模型，于是 `from app.models import BrandConsistency` 会直接 ImportError，
而模块本身看起来一切正常。
"""

from app.models.agents import (
    AudienceSegment,
    BudgetAllocation,
    ChannelPlan,
    CopyOutput,
    FunnelStage,
    KPI,
    MarketingPlan,
    OptimizationOutput,
    ReviewOutput,
    ScheduleItem,
    StrategyOutput,
    VisualOutput,
)
from app.models.assets import ImageAsset, ImageRequest, ImageStatus, PlatformAsset
from app.models.brand import BrandCheck, BrandConsistency
from app.models.campaign import (
    AgentStep,
    BrandProfile,
    CampaignRequest,
    CampaignResponse,
    CampaignSummary,
)
from app.models.context import CampaignContext
from app.models.parsing import Score, StrMap, StringList, coerce_partial, extract_json_object
from app.models.vision import (
    ConsistencyReport,
    OCRRequest,
    OCRResult,
    OCRStatus,
    PlatformVisionReview,
    ReadabilityReport,
    TextRegion,
    VisionReview,
)

__all__ = [
    "AgentStep",
    "AudienceSegment",
    "BrandCheck",
    "BrandConsistency",
    "BrandProfile",
    "BudgetAllocation",
    "CampaignContext",
    "CampaignRequest",
    "CampaignResponse",
    "CampaignSummary",
    "ConsistencyReport",
    "ChannelPlan",
    "CopyOutput",
    "FunnelStage",
    "ImageAsset",
    "ImageRequest",
    "ImageStatus",
    "KPI",
    "MarketingPlan",
    "OCRRequest",
    "OCRResult",
    "OCRStatus",
    "OptimizationOutput",
    "PlatformAsset",
    "PlatformVisionReview",
    "ReadabilityReport",
    "ReviewOutput",
    "ScheduleItem",
    "Score",
    "StrMap",
    "StrategyOutput",
    "StringList",
    "TextRegion",
    "VisionReview",
    "VisualOutput",
    "coerce_partial",
    "extract_json_object",
]

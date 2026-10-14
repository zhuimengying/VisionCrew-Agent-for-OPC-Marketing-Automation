"""数据模型统一出口。

**新增模型时记得同步这里**：这个文件曾经漏掉 `vision` 与 `brand` 两个模块的
模型，于是 `from app.models import BrandConsistency` 会直接 ImportError，
而模块本身看起来一切正常。
"""

from app.models.agents import (
    CopyOutput,
    OptimizationOutput,
    ReviewOutput,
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
    "BrandCheck",
    "BrandConsistency",
    "BrandProfile",
    "CampaignContext",
    "CampaignRequest",
    "CampaignResponse",
    "CampaignSummary",
    "ConsistencyReport",
    "CopyOutput",
    "ImageAsset",
    "ImageRequest",
    "ImageStatus",
    "OCRRequest",
    "OCRResult",
    "OCRStatus",
    "OptimizationOutput",
    "PlatformAsset",
    "PlatformVisionReview",
    "ReadabilityReport",
    "ReviewOutput",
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

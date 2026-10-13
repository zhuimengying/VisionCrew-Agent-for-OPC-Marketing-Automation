"""图文评审契约：图中文字可读性 + 图文一致性。

对应迭代计划 V0.3 里的两项收尾工作。它们的评审对象是**最终图片**，
而 `agents.ReviewOutput` 评的是**文本方案**，两者关注点不同，因此分开建模：

- `ReviewOutput`（模型给的）：策略是否清晰、文案是否有转化力……
- `VisionReview`（算出来的）：图里的字够不够大、清不清楚、和文案对不对得上

所有字段都带默认值。历史记录里没有这一块时必须仍能反序列化，
这是本项目的既有约定（见 `models/agents.py` 的说明）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.models.parsing import Score, StringList

#: ok=识别成功；unavailable=没有可用后端（例如未安装 rapidocr）；
#: failed=后端可用但这次识别失败
OCRStatus = Literal["ok", "unavailable", "failed"]


class TextRegion(BaseModel):
    """OCR 从图中检出的一个文字块。

    这里刻意不只存文字，还把「判读可读性需要的事实」一起带出来
    （高度、对比度、是否贴边）。这样评审逻辑只做阈值判断，
    不需要再去碰图片——换一个 OCR 后端也不用改评审代码。
    """

    text: str = ""
    #: 识别置信度，0-1
    confidence: float = 0.0
    #: 文字块高度（像素），用作字号的近似值
    height: float = 0.0
    #: 文字块高度占图片高度的比例。跨尺寸可比，所以阈值判它而不是判像素
    height_ratio: float = 0.0
    #: 文字与背景的 WCAG 对比度（1-21）；图片不可读时为 None
    contrast_ratio: float | None = None
    #: 文字块是否贴边——贴边意味着有被裁切的风险
    near_edge: bool = False


class OCRRequest(BaseModel):
    """一次文字识别请求。"""

    #: 图片地址：data URI、/generated/<文件名> 或 http(s) URL
    image_url: str
    platform: str = ""
    size: str = ""


class OCRResult(BaseModel):
    """一次文字识别的结果。

    与 `ImageAsset` 同一约定：**失败不抛异常**，而是编码进 `status`。
    多平台并发识别时，单个平台失败不应该拖垮整批。
    """

    status: OCRStatus = "failed"
    #: 后端标识（rapidocr / stub / none），用于在响应里说明「谁认的字」
    backend: str = ""
    regions: list[TextRegion] = Field(default_factory=list)
    error: str | None = None
    elapsed_ms: int = 0

    @property
    def texts(self) -> list[str]:
        """按检出顺序返回文字，忽略空白块。"""
        return [region.text for region in self.regions if region.text.strip()]


class ReadabilityReport(BaseModel):
    """图中文字的可读性评估。"""

    #: 是否真的算过（OCR 没跑起来时为 False，此时所有分数无意义）
    available: bool = False
    region_count: int = 0
    #: 最小字号占比；0 表示没有可用文字块
    min_height_ratio: float = 0.0
    #: 最低对比度；None 表示无法计算
    min_contrast_ratio: float | None = None
    #: 是否存在贴边文字
    has_edge_risk: bool = False
    score: Score = 0
    issues: StringList = Field(default_factory=list)


class ConsistencyReport(BaseModel):
    """图文一致性：图上出现的文字与文案对不对得上。"""

    available: bool = False
    score: Score = 0
    #: 图中确实出现的期望关键词
    matched: StringList = Field(default_factory=list)
    #: 期望出现但图中没找到的关键词
    missing: StringList = Field(default_factory=list)
    #: 命中程度 0-1，允许部分匹配
    coverage: float = 0.0
    issues: StringList = Field(default_factory=list)


class PlatformVisionReview(BaseModel):
    """单个平台的图文评审结果。"""

    platform: str = ""
    ocr: OCRStatus = "unavailable"
    ocr_backend: str = ""
    ocr_error: str | None = None
    #: 图上识别到的全部文字
    texts: StringList = Field(default_factory=list)
    readability: ReadabilityReport = Field(default_factory=ReadabilityReport)
    consistency: ConsistencyReport = Field(default_factory=ConsistencyReport)
    #: 该平台总分 = 可读性与一致性的均值（两者都不可用时为 0）
    score: Score = 0
    elapsed_ms: int = 0


class VisionReview(BaseModel):
    """整次生成的图文评审汇总。"""

    platforms: dict[str, PlatformVisionReview] = Field(default_factory=dict)
    overall_score: Score = 0
    readability_score: Score = 0
    consistency_score: Score = 0
    #: 是否至少有一个平台成功完成了识别
    ocr_available: bool = False
    #: 本次实际使用的后端标识
    ocr_backend: str = ""
    #: 汇总的问题描述，前端可直接展示
    issues: StringList = Field(default_factory=list)


__all__ = [
    "ConsistencyReport",
    "OCRRequest",
    "OCRResult",
    "OCRStatus",
    "PlatformVisionReview",
    "ReadabilityReport",
    "TextRegion",
    "VisionReview",
]

"""品牌一致性评分契约。

对应迭代计划 V0.4 的最后一项「生成品牌一致性评分」。

它与另外两块评分刻意分开，与 V0.3 里 vision 不并入 score 是同一条理由：

- `ReviewOutput`（模型给的）：文本方案的四个维度；
- `VisionReview`（算出来的）：图里的字清不清楚、文案上没上到图上；
- `BrandConsistency`（算出来的）：产出有没有守住品牌档案的约束。

三者来源不同，合并会让「分数掉了」无法归因。

**只评客观可验证的维度。** 品牌档案里 `visual_style` / `logo_instruction`
这类描述性字段会被喂进提示词影响生成，但没法从产出里验证是否被遵守，
所以不参与打分 —— 与其编一个分数，不如如实不评。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.parsing import Score, StringList


class BrandCheck(BaseModel):
    """单项品牌检查的结果。"""

    #: 机器名，前端可据此做图标/分组
    key: str = ""
    #: 中文展示名
    label: str = ""
    #: 品牌档案里没声明这一项时为 False，该维度**不计入总分**
    available: bool = False
    score: Score = 0
    #: 一句话结论，可直接展示
    detail: str = ""
    issues: StringList = Field(default_factory=list)


class BrandConsistency(BaseModel):
    """整次生成的品牌一致性评分。

    没提供品牌档案、或档案里什么都没约束时 `available=False`，表示「未评」，
    而不是「品牌一致性差」。这与 `VisionReview.ocr_available=False` 是同一条
    原则：不要用 0 分去传达「没评」，那会被读成相反的结论。
    """

    available: bool = False
    #: 各**已声明**维度的平均分
    score: Score = 0
    checks: list[BrandCheck] = Field(default_factory=list)
    #: 汇总问题，与 warnings 的口径一致，便于直接展示
    issues: StringList = Field(default_factory=list)


__all__ = ["BrandCheck", "BrandConsistency"]

"""评审 Agent：对策略/文案/视觉方案做多维评分。

评审的对象是**文本方案**，不是最终图片。

图片级评审（OCR 文字可读性、图文一致性）已在 V0.3 落地，但**没有**按本文件
原先的建议做成 Agent：`BaseAgent` 的契约是「拿 LLM 生成结构化输出」，
而图片级评审读像素、按阈值判定，全程不调用模型。它落在
`app/pipeline/vision_review.py`，与 `AssetComposer` 平级。

V0.4 的品牌一致性评分同理，落在 `app/pipeline/brand_review.py`。

换句话说：**这个文件不需要为了新增评审而改动**，这一点原判断是对的；
只是新评审的归属地不是 Agent 层，而是 pipeline 层。
"""

from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.prompts import as_json, format_request
from app.models.agents import ReviewOutput
from app.models.context import CampaignContext


class ReviewerAgent(BaseAgent[ReviewOutput]):
    name = "reviewer"
    title = "评审 Agent"
    output_model = ReviewOutput
    system_prompt = (
        "你是营销内容评审 Agent，请客观评分。只输出 JSON 对象，不要 Markdown 代码块。"
        "字段要求：overall_score 为 0-100 的整数；dimensions 为对象，"
        "键是评分维度、值是 0-100 的整数；strengths 与 risks 为字符串数组。"
        "评分维度请固定使用：策略清晰度、文案转化力、视觉可执行性、平台适配度。"
    )

    def fallback(self, ctx: CampaignContext) -> ReviewOutput:
        return ReviewOutput(
            overall_score=84,
            dimensions={
                "策略清晰度": 86,
                "文案转化力": 82,
                "视觉可执行性": 85,
                "平台适配度": 83,
            },
            strengths=["流程完整", "卖点表达明确", "便于扩散模型执行"],
            risks=[
                "真实图片质量仍依赖图像生成接口",
                # 品牌一致性评分已落地（见 pipeline/brand_review.py），
                # 所以风险不再是「没有品牌档案」，而是「档案填得不全」——
                # 没声明的维度不会被评分，也就不会被发现问题。
                "品牌一致性只在档案声明过的维度上生效",
            ],
        )

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        strategy = ctx.require_strategy()
        copy = ctx.require_copy()
        visual = ctx.require_visual()
        return (
            "请评审以下营销素材方案，并给出评分与改进风险。\n\n"
            f"{format_request(ctx.request)}\n\n"
            f"营销策略：{as_json(strategy.model_dump())}\n"
            f"文案：{as_json(copy.model_dump())}\n"
            f"视觉方案：{as_json(visual.model_dump())}\n\n"
            "请输出 JSON，字段：overall_score、dimensions、strengths、risks。"
        )


__all__ = ["ReviewerAgent"]

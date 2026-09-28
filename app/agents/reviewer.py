"""评审 Agent：对策略/文案/视觉方案做多维评分。

评审的对象是**文本方案**，不是最终图片。图片级的评审（OCR 文字可读性、
图文一致性）属于 V0.3 的后续工作，届时可以通过新增一个 Agent 实现，
不必改动本文件。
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
                "品牌一致性需要沉淀品牌档案",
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

"""优化 Agent：依据评审意见给出可执行优化与改写后的视觉提示词。

`optimized_prompt` 会被 `pipeline.composer` 优先用于图像生成，
因此这里是「评审 → 自优化」闭环的实际落点。
"""

from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.prompts import as_json, format_request
from app.models.agents import OptimizationOutput
from app.models.context import CampaignContext


class OptimizerAgent(BaseAgent[OptimizationOutput]):
    name = "optimizer"
    title = "优化 Agent"
    output_model = OptimizationOutput
    system_prompt = (
        "你是营销优化 Agent，请根据评审意见提出可执行优化。只输出 JSON 对象，"
        "不要 Markdown 代码块。字段要求：optimized_actions 为字符串数组；"
        "optimized_prompt 为改写后的图像提示词（英文，需在视觉提示词基础上改进）；"
        "next_iteration_focus 为字符串。"
    )

    def fallback(self, ctx: CampaignContext) -> OptimizationOutput:
        # 兜底时也基于真实的上游产物改写，而不是给一段与输入无关的固定文本
        base_prompt = ""
        if ctx.visual is not None:
            base_prompt = ctx.visual.image_prompt.strip()

        optimized = ", ".join(
            part for part in (base_prompt, "concise Chinese ad layout", "clear product value") if part
        )
        return OptimizationOutput(
            optimized_actions=[
                "标题压缩到 14 字以内，提高移动端首屏识别度。",
                "视觉提示词加入产品材质、光线和背景约束。",
                "每个平台保留一个主卖点，避免信息拥挤。",
            ],
            optimized_prompt=optimized,
            next_iteration_focus="接入真实图像生成后，用视觉评分结果自动改写 prompt。",
        )

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        strategy = ctx.require_strategy()
        copy = ctx.require_copy()
        visual = ctx.require_visual()
        review = ctx.require_review()
        return (
            "请根据评审意见优化方案，并输出改写后的图像提示词。\n\n"
            f"{format_request(ctx.request)}\n\n"
            f"营销策略：{as_json(strategy.model_dump())}\n"
            f"文案：{as_json(copy.model_dump())}\n"
            f"视觉方案：{as_json(visual.model_dump())}\n"
            f"评审意见：{as_json(review.model_dump())}\n\n"
            "请输出 JSON，字段：optimized_actions、optimized_prompt、next_iteration_focus。"
        )


__all__ = ["OptimizerAgent"]

"""视觉 Agent：把方案转成扩散模型可用提示词与版面约束。

注意这里只负责「提示词」，不负责真正调用图像接口——
出图是 `pipeline.composer` 的职责。分开之后，视觉提示词的质量和
图像接口的可用性可以各自独立测试与替换。
"""

from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.prompts import as_json, format_platform_constraints, format_request
from app.models.agents import VisualOutput
from app.models.context import CampaignContext
from app.platforms.specs import normalize_platforms


class VisualAgent(BaseAgent[VisualOutput]):
    name = "visual"
    title = "视觉 Agent"
    output_model = VisualOutput
    system_prompt = (
        "你是视觉生成 Agent，负责把营销方案转成扩散模型可用的提示词。"
        "只输出 JSON 对象，不要 Markdown 代码块，不要任何解释文字。"
        "字段要求：image_prompt、negative_prompt、layout 为字符串；"
        "style_keywords 为字符串数组。image_prompt 建议使用英文，便于扩散模型理解。"
    )

    def fallback(self, ctx: CampaignContext) -> VisualOutput:
        request = ctx.request
        return VisualOutput(
            image_prompt=(
                f"Commercial poster for {request.product_name}, "
                "clean product-centered composition, premium lighting, "
                "realistic marketing visual, high conversion e-commerce style"
            ),
            negative_prompt="low quality, blurry, distorted text, watermark, messy layout",
            layout="产品居中偏右，左侧放标题和三条卖点，底部放行动按钮。",
            style_keywords=["清爽", "可信", "高转化", "平台友好"],
        )

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        strategy = ctx.require_strategy()
        copy = ctx.require_copy()
        platforms = normalize_platforms(ctx.request.platforms)
        return (
            "请生成视觉方案，提示词需要适配下列各平台的画布与排版要求。\n\n"
            f"{format_request(ctx.request)}\n\n"
            "平台约束：\n"
            f"{format_platform_constraints(platforms)}\n\n"
            f"营销策略：{as_json(strategy.model_dump())}\n"
            f"文案：{as_json(copy.model_dump())}\n\n"
            "请输出 JSON，字段：image_prompt、negative_prompt、layout、style_keywords。"
        )


__all__ = ["VisualAgent"]

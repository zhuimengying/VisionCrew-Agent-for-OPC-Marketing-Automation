"""文案 Agent：基于产品信息与策略产出多平台文案。"""

from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.prompts import as_json, format_request
from app.models.agents import CopyOutput
from app.models.context import CampaignContext


class CopywriterAgent(BaseAgent[CopyOutput]):
    name = "copywriter"
    title = "文案 Agent"
    output_model = CopyOutput
    system_prompt = (
        "你是中文商业文案 Agent。只输出 JSON 对象，不要 Markdown 代码块，不要任何解释文字。"
        "字段要求：headline、sub_headline、cta 为字符串；selling_copy 为字符串数组；"
        "platform_copy 为对象，键是平台名、值是该平台专属文案。"
    )

    def fallback(self, ctx: CampaignContext) -> CopyOutput:
        request = ctx.request
        return CopyOutput(
            headline=f"{request.product_name}，让好产品自己会说话",
            sub_headline="为目标用户快速讲清价值、场景和购买理由。",
            selling_copy=[
                "一眼看懂核心卖点",
                "适合日常分享与平台投放",
                "强化信任感和行动引导",
            ],
            cta=request.brand_profile.default_cta.strip() or "立即了解",
            platform_copy={
                name: f"{name}版本：突出场景、卖点和行动按钮。"
                for name in request.platforms
            },
        )

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        strategy = ctx.require_strategy()
        return (
            "请基于产品信息与营销策略，生成多平台营销文案。\n\n"
            f"{format_request(ctx.request)}\n\n"
            f"营销策略：{as_json(strategy.model_dump())}\n\n"
            "请输出 JSON，字段：headline、sub_headline、selling_copy、cta、platform_copy。"
        )


__all__ = ["CopywriterAgent"]

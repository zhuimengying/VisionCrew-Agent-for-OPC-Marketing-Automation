"""策划 Agent：产出定位、卖点、内容角度与分平台策略。"""

from __future__ import annotations

from app.agents.base import BaseAgent
from app.agents.prompts import format_platform_constraints, format_request
from app.models.agents import StrategyOutput
from app.models.context import CampaignContext
from app.platforms.specs import normalize_platforms


class StrategyAgent(BaseAgent[StrategyOutput]):
    name = "strategy"
    title = "策划 Agent"
    output_model = StrategyOutput
    system_prompt = (
        "你是资深营销策划 Agent。只输出 JSON 对象，不要 Markdown 代码块，不要任何解释文字。"
        "字段要求：positioning 为字符串；core_selling_points 为字符串数组；"
        "content_angle 为字符串；platform_strategy 为对象，键是平台名、值是该平台的策略描述。"
    )

    def fallback(self, ctx: CampaignContext) -> StrategyOutput:
        request = ctx.request
        platforms = normalize_platforms(request.platforms)
        return StrategyOutput(
            positioning=f"{request.product_name}面向{request.target_audience}的高信任转化型内容。",
            core_selling_points=[
                "解决明确痛点",
                "突出使用场景",
                "降低首次购买决策成本",
            ],
            content_angle="用真实场景展示产品价值，以强视觉记忆点承接转化。",
            platform_strategy={
                item.display_name: f"围绕「{item.spec.cta_style}」展开，{item.spec.notes}"
                for item in platforms
            },
        )

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        platforms = normalize_platforms(ctx.request.platforms)
        return (
            "请为以下 OPC 产品生成营销策略，需覆盖全部投放平台。\n\n"
            f"{format_request(ctx.request)}\n\n"
            "平台约束：\n"
            f"{format_platform_constraints(platforms)}\n\n"
            "请输出 JSON，字段：positioning、core_selling_points、content_angle、platform_strategy。"
        )


__all__ = ["StrategyAgent"]

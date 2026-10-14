"""提示词组装工具。

集中在这里而不是散落在各 Agent 里，好处是格式统一、要改口径只改一处，
而且每个 Agent 文件只剩下「业务语义」，读起来很短。
"""

from __future__ import annotations

import json
from typing import Any, Sequence

from app.models.campaign import CampaignRequest
from app.platforms.specs import ResolvedPlatform


def format_request(request: CampaignRequest) -> str:
    """把用户输入渲染成提示词片段。"""
    return "\n".join(
        [
            f"产品名称：{request.product_name}",
            f"产品信息：{request.product_info}",
            f"目标人群：{request.target_audience}",
            f"品牌调性：{request.brand_tone}",
            f"投放平台：{', '.join(request.platforms)}",
            f"营销目标：{request.goal}",
            f"活动周期：{request.campaign_start or '待补充'} 至 {request.campaign_end or '待补充'}",
            f"投放预算：{request.budget or '待补充'} {request.currency}",
            f"产品价格：{request.product_price or '待补充'}",
            f"可接受获客成本：{request.max_cac or '待补充'}",
            f"促销边界：{request.promotion_constraints or '待补充，不能自行承诺优惠'}",
            f"目标地区：{request.target_region or '待补充'}",
            f"当前基线：{request.baseline or '待补充'}",
            f"成交渠道：{request.conversion_channel or '待补充'}",
            f"主要转化动作：{request.primary_conversion or '待补充'}",
            f"品牌档案：{as_json(request.brand_profile.model_dump())}",
        ]
    )


def format_platform_constraints(platforms: Sequence[ResolvedPlatform]) -> str:
    """把平台规格渲染成约束清单，让模型知道每个平台的硬性限制。"""
    if not platforms:
        return "（未指定平台约束）"
    return "\n".join(
        f"- {item.display_name}：画布 {item.spec.size}（{item.spec.aspect_ratio}），"
        f"标题不超过 {item.spec.title_max_chars} 字，主卖点 {item.spec.selling_point_count} 条，"
        f"语气 {item.spec.cta_style}；{item.spec.notes}"
        for item in platforms
    )


def as_json(value: Any) -> str:
    """把上一步产物嵌入提示词。紧凑格式，省 token。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


__all__ = ["as_json", "format_platform_constraints", "format_request"]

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
        "content_angle 为字符串；platform_strategy 为对象，键是平台名、值是该平台的策略描述；"
        "marketing_plan 必须包含目标、受众细分、转化漏斗、渠道计划、排期、预算、KPI、前提和风险。"
        "status 在输入信息足以形成可执行计划时填 ready，关键信息不足时填 draft；"
        "用户未提供预算、周期、价格、基线或地区时，相关金额、日期和目标填写‘待补充’，"
        "不可编造数字；可提供不含数值承诺的阶段安排，并列出需要用户确认的前提。"
        "不得虚构折扣、赠品或产品效果；促销方案要以用户已提供的经营条件为依据。"
    )

    def fallback(self, ctx: CampaignContext) -> StrategyOutput:
        request = ctx.request
        platforms = normalize_platforms(request.platforms)
        campaign_period = (
            f"{request.campaign_start or '待补充'} 至 {request.campaign_end or '待补充'}"
            if request.campaign_start or request.campaign_end
            else "待补充"
        )
        budget_total = (
            f"{request.budget} {request.currency}".strip()
            if request.budget
            else "待补充"
        )
        missing_inputs = [
            label
            for value, label in (
                (request.budget, "投放预算"),
                (request.campaign_start and request.campaign_end, "完整活动周期"),
                (request.product_price, "产品价格"),
                (request.baseline, "当前数据基线"),
                (request.target_region, "目标地区"),
                (request.conversion_channel, "成交渠道"),
                (request.primary_conversion, "主要转化动作"),
            )
            if not value
        ]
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
            marketing_plan={
                "status": "draft",
                "positioning": f"面向{request.target_audience}的{request.product_name}营销方案",
                "objective": request.goal,
                "primary_conversion": request.primary_conversion or request.goal,
                "target_audience": [request.target_audience],
                "audience_segments": [
                    {
                        "name": request.target_audience,
                        "need": "结合访谈或现有客户数据验证具体需求",
                        "message": request.product_info,
                        "objection": "待通过客户反馈验证",
                        "response": "以可核验的产品信息和真实使用证据回应",
                    }
                ],
                "selling_points": [request.product_info],
                "core_message": request.product_info,
                "offer_strategy": request.promotion_constraints or "未提供促销边界，待确认后再制定，不默认承诺优惠。",
                "funnel": [
                    {
                        "stage": "认知",
                        "channel": "、".join(item.display_name for item in platforms),
                        "action": "触达目标受众并呈现明确使用场景",
                        "content": request.product_info,
                        "metric": "曝光与触达人数；目标值待补充",
                    },
                    {
                        "stage": "考虑",
                        "channel": "、".join(item.display_name for item in platforms),
                        "action": "用具体卖点和真实证据回答购买疑问",
                        "content": "产品卖点说明、使用演示与常见问题",
                        "metric": "互动、商品访问或咨询；目标值待补充",
                    },
                    {
                        "stage": "转化",
                        "channel": request.conversion_channel or "按用户选定的成交渠道承接",
                        "action": request.primary_conversion or request.goal,
                        "content": "渠道专属行动引导与购买信息",
                        "metric": "转化数、转化率及获客成本；目标值待补充",
                    },
                ],
                "channels": [
                    {
                        "platform": item.display_name,
                        "role": (
                            "生活场景种草与需求验证" if item.spec.key == "xiaohongshu"
                            else "短视频触达与使用演示" if item.spec.key == "douyin"
                            else "商品信息呈现与购买决策承接" if item.spec.key == "ecommerce"
                            else "按所选平台定位承接目标"
                        ),
                        "content_pillar": f"{request.product_info}；重点表达：{request.product_name}的真实使用场景",
                        "format": f"{item.spec.notes}；标题不超过{item.spec.title_max_chars}字",
                        "cadence": "待结合活动周期补充",
                        "cta": item.spec.cta_style,
                        "publish_notes": "发布前核实产品信息、素材和平台规则",
                    }
                    for item in platforms
                ],
                "schedule": [
                    {
                        "period": "启动前（具体日期待补充）",
                        "objective": "补齐投放条件并完成素材审核",
                        "tasks": ["确认预算、周期、成交渠道与转化口径", "核验受众需求、产品信息和合规宣称", "制作并审核各渠道素材"],
                        "deliverables": ["目标与测量口径", "审核通过的渠道素材", "埋点/数据记录表"],
                    },
                    {
                        "period": "投放执行（按活动周期拆分，日期待补充）",
                        "objective": "分阶段验证渠道和内容表现",
                        "tasks": ["按渠道记录曝光、互动、访问和转化", "基于数据调整内容与预算，不在无数据时预设加投"],
                        "deliverables": ["渠道数据记录", "阶段优化记录"],
                    },
                    {
                        "period": "活动结束后（具体日期待补充）",
                        "objective": "核算结果并沉淀下一轮决策依据",
                        "tasks": ["汇总实际花费与转化结果", "对比目标、渠道及素材表现", "记录可复用结论与未验证假设"],
                        "deliverables": ["活动复盘报告", "下一轮测试建议"],
                    },
                ],
                "campaign_period": campaign_period,
                "budget_total": budget_total,
                "budget_allocations": [
                    {
                        "channel": item.display_name,
                        "amount": "待补充",
                        "rationale": "确认总预算、渠道成本与转化数据后再分配",
                    }
                    for item in platforms
                ],
                "kpis": [
                    {"name": "触达", "definition": "曝光量或触达人数", "target": "待补充", "measurement": "各平台后台数据"},
                    {"name": "兴趣", "definition": "互动、商品访问或咨询量", "target": "待补充", "measurement": "各平台后台及自有数据记录"},
                    {"name": "转化", "definition": "按已确认口径统计的成交或目标行为", "target": "待补充", "measurement": "订单/线索数据与归因口径"},
                    {"name": "效率", "definition": "单次转化成本或投入产出表现", "target": "待补充", "measurement": "实际投放支出与归因转化"},
                ],
                "assumptions": ([
                    f"以下信息尚未提供：{'、'.join(missing_inputs)}。涉及的日期、预算和目标值不作臆测。"
                ] if missing_inputs else []) + [
                    "投放前需确认产品宣称、库存、履约能力及各平台合规要求。"
                ],
                "risks": [
                    "缺少关键经营数据时，暂不能给出可信的量化投放目标和渠道预算。"
                    if missing_inputs else "投放效果仍受平台竞价、素材表现和履约能力影响，需按实际数据复盘。"
                ],
            },
        )

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        platforms = normalize_platforms(ctx.request.platforms)
        return (
            "请为以下产品制定完整、可执行的营销计划，需覆盖全部投放平台。不要只给概念性定位。\n"
            "为每个平台说明渠道角色、内容支柱、发布形式、频率建议、行动引导和发布注意事项；"
            "提供从认知到转化的漏斗步骤、受众细分及其异议回应、分阶段执行排期、预算分配、"
            "可跟踪 KPI 的定义与目标。未知数据不要猜，金额/日期/数值目标写‘待补充’，"
            "并在 assumptions 中列明需要用户确认的信息。排期不得伪造具体日期。"
            "不得虚构折扣、赠品、库存或产品效果；缺少价格、活动周期、预算、地区或历史数据时，"
            "请逐项使用用户填写的活动周期、预算、产品价格、获客成本、促销边界、目标地区、基线、成交渠道和转化动作；"
            "没有提供的项标为待补充，不能自行推导为已确认数据。只要关键经营数据仍缺失，status 设为 draft。\n\n"
            f"{format_request(ctx.request)}\n\n"
            "平台约束：\n"
            f"{format_platform_constraints(platforms)}\n\n"
            "请输出 JSON，字段：positioning、core_selling_points、content_angle、platform_strategy、marketing_plan。"
        )


__all__ = ["StrategyAgent"]

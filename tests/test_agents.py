"""单个 Agent 的行为测试。

每个 Agent 都是独立可测的——这是拆分成「一文件一 Agent」的直接收益。
"""

from __future__ import annotations

import pytest

from app.agents import (
    BaseAgent,
    CopywriterAgent,
    OptimizerAgent,
    ReviewerAgent,
    StrategyAgent,
    VisualAgent,
)
from app.agents.prompts import format_request
from app.errors import AgentError, LLMError
from app.models.agents import VisualOutput
from app.models.campaign import CampaignRequest
from app.models.context import CampaignContext
from tests.fakes import StubLLMClient

ALL_AGENTS = (StrategyAgent, CopywriterAgent, VisualAgent, ReviewerAgent, OptimizerAgent)


def _context(platforms: list[str] | None = None) -> CampaignContext:
    return CampaignContext(
        request=CampaignRequest(
            product_name="轻量便携咖啡杯",
            product_info="一款适合通勤的保温咖啡杯产品信息。",
            target_audience="城市白领",
            platforms=platforms if platforms is not None else ["小红书", "抖音"],
        )
    )


def _full_context(platforms: list[str] | None = None) -> CampaignContext:
    """填好全部上游产物的上下文，供评审/优化这类非首步 Agent 使用。"""
    ctx = _context(platforms)
    ctx.strategy = StrategyAgent(StubLLMClient()).fallback(ctx)
    ctx.copy = CopywriterAgent(StubLLMClient()).fallback(ctx)
    ctx.visual = VisualAgent(StubLLMClient()).fallback(ctx)
    return ctx


class TestAgentContract:
    def test_every_agent_declares_identity(self) -> None:
        for agent_cls in ALL_AGENTS:
            assert issubclass(agent_cls, BaseAgent)
            assert agent_cls.name, f"{agent_cls.__name__} 缺少 name"
            assert agent_cls.title, f"{agent_cls.__name__} 缺少 title"
            assert agent_cls.output_model is not None

    def test_agent_names_are_unique(self) -> None:
        """名字要作为步骤标识与上下文键，重复会导致难以定位的问题。"""
        names = [agent_cls.name for agent_cls in ALL_AGENTS]
        assert len(names) == len(set(names))

    def test_missing_identity_is_rejected(self) -> None:
        class Nameless(BaseAgent):  # type: ignore[type-arg]
            output_model = VisualOutput

            def fallback(self, ctx):  # pragma: no cover - 不应被调用
                raise NotImplementedError

            def build_user_prompt(self, ctx):  # pragma: no cover
                raise NotImplementedError

        with pytest.raises(Exception):
            Nameless(StubLLMClient())


class TestFallbacks:
    """兜底内容必须与用户输入相关，否则演示模式下所有产品输出一模一样。"""

    def test_strategy_depends_on_request(self) -> None:
        output = StrategyAgent(StubLLMClient()).fallback(_context())
        assert "轻量便携咖啡杯" in output.positioning
        assert set(output.platform_strategy) == {"小红书", "抖音"}
        plan = output.marketing_plan
        assert plan.objective == "提升转化"
        assert {item.stage for item in plan.funnel} == {"认知", "考虑", "转化"}
        assert {item.platform for item in plan.channels} == {"小红书", "抖音"}
        assert plan.budget_total == "待补充"
        assert all(item.target == "待补充" for item in plan.kpis)

    def test_strategy_uses_provided_campaign_inputs(self) -> None:
        context = _context()
        context.request = context.request.model_copy(update={
            "campaign_start": "2026-11-01",
            "campaign_end": "2026-11-30",
            "budget": "50000",
            "currency": "人民币",
            "product_price": "199 元/件",
            "max_cac": "60 元/单",
            "promotion_constraints": "不提供赠品",
            "target_region": "中国大陆",
            "baseline": "月均成交 300 单",
            "conversion_channel": "天猫店铺",
            "primary_conversion": "完成首购",
        })

        plan = StrategyAgent(StubLLMClient()).fallback(context).marketing_plan
        prompt = format_request(context.request)

        assert plan.campaign_period == "2026-11-01 至 2026-11-30"
        assert plan.budget_total == "50000 人民币"
        assert plan.primary_conversion == "完成首购"
        assert plan.offer_strategy == "不提供赠品"
        assert all(value in prompt for value in (
            "2026-11-01", "50000", "199 元/件", "60 元/单", "中国大陆",
            "月均成交 300 单", "天猫店铺", "完成首购",
        ))

    def test_copywriter_covers_every_platform(self) -> None:
        output = CopywriterAgent(StubLLMClient()).fallback(_context(["小红书", "抖音", "电商主图"]))
        assert set(output.platform_copy) == {"小红书", "抖音", "电商主图"}
        assert output.cta

    def test_visual_mentions_product(self) -> None:
        output = VisualAgent(StubLLMClient()).fallback(_context())
        assert "轻量便携咖啡杯" in output.image_prompt
        assert output.negative_prompt

    def test_reviewer_has_all_dimensions(self) -> None:
        output = ReviewerAgent(StubLLMClient()).fallback(_context())
        assert 0 <= output.overall_score <= 100
        assert set(output.dimensions) == {"策略清晰度", "文案转化力", "视觉可执行性", "平台适配度"}

    def test_optimizer_builds_on_visual_output(self) -> None:
        ctx = _context()
        ctx.visual = VisualOutput(image_prompt="原始视觉提示词")
        output = OptimizerAgent(StubLLMClient()).fallback(ctx)
        assert "原始视觉提示词" in output.optimized_prompt

    def test_optimizer_survives_missing_visual(self) -> None:
        output = OptimizerAgent(StubLLMClient()).fallback(_context())
        assert output.optimized_prompt


class TestRun:
    async def test_uses_model_output_when_available(self) -> None:
        llm = StubLLMClient(
            responses=[
                {
                    "overall_score": 95,
                    "dimensions": {"策略清晰度": 90},
                    "strengths": ["模型给的优点"],
                    "risks": ["模型给的风险"],
                }
            ]
        )
        outcome = await ReviewerAgent(llm).run(_full_context())
        assert outcome.degraded is False
        assert outcome.error is None
        assert outcome.elapsed_ms >= 0
        assert outcome.output.overall_score == 95
        assert outcome.output.strengths == ["模型给的优点"]

    async def test_degrades_on_llm_error_instead_of_raising(self) -> None:
        ctx = _context()
        outcome = await StrategyAgent(StubLLMClient(error=LLMError("模拟超时"))).run(ctx)

        assert outcome.degraded is True
        assert "模拟超时" in (outcome.error or "")
        # 兜底内容仍然可用，流水线可以继续
        assert "轻量便携咖啡杯" in outcome.output.positioning
        assert len(ctx.warnings) == 1
        assert "策划 Agent" in ctx.warnings[0]

    async def test_partially_coerces_malformed_output(self) -> None:
        """一个字段类型不对，不应丢掉整份模型输出。"""
        llm = StubLLMClient(responses=[{"overall_score": "92分", "dimensions": "这不是对象"}])
        outcome = await ReviewerAgent(llm).run(_full_context())

        assert outcome.degraded is False
        assert outcome.output.overall_score == 92  # "92分" 被正确解析
        assert len(outcome.output.dimensions) == 4  # 坏字段回退到兜底

    async def test_wiring_errors_propagate_instead_of_degrading(self) -> None:
        """接线错误必须抛出。

        若把 AgentError 也当成「外部依赖失败」降级，代码 bug 就会被伪装成
        「模型服务故障」，排查时会被带到完全错误的方向。
        """
        with pytest.raises(AgentError):
            await ReviewerAgent(StubLLMClient()).run(_context())

    async def test_prompt_includes_platform_constraints(self) -> None:
        llm = StubLLMClient()
        await StrategyAgent(llm).run(_context(["小红书"]))
        assert "1024x1536" in llm.calls[0]["user"]


class TestGuards:
    def test_missing_upstream_product_raises(self) -> None:
        """缺前置产物要立刻报错，而不是在深处 KeyError。"""
        agent = CopywriterAgent(StubLLMClient())
        with pytest.raises(AgentError):
            agent.build_user_prompt(_context())

    def test_optimizer_requires_review(self) -> None:
        ctx = _context()
        ctx.strategy = StrategyAgent(StubLLMClient()).fallback(ctx)
        ctx.copy = CopywriterAgent(StubLLMClient()).fallback(ctx)
        ctx.visual = VisualAgent(StubLLMClient()).fallback(ctx)

        with pytest.raises(AgentError):
            OptimizerAgent(StubLLMClient()).build_user_prompt(ctx)

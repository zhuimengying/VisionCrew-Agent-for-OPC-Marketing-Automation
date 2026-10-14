"""编排器与素材合成的测试。

覆盖三件事：步骤顺序、提示词优先级、以及**单平台失败不影响整批**。
"""

from __future__ import annotations

from app.agents import (
    CopywriterAgent,
    OptimizerAgent,
    ReviewerAgent,
    StrategyAgent,
    VisualAgent,
)
from app.errors import LLMError
from app.models.agents import CopyOutput, OptimizationOutput, VisualOutput
from app.models.campaign import BrandProfile, CampaignRequest
from app.models.context import CampaignContext
from app.pipeline.composer import AssetComposer
from app.pipeline.orchestrator import CampaignOrchestrator
from tests.fakes import StubImageClient, StubLLMClient


def _request(platforms: list[str]) -> CampaignRequest:
    return CampaignRequest(
        product_name="轻量便携咖啡杯",
        product_info="一款适合通勤的保温咖啡杯产品信息。",
        target_audience="城市白领",
        platforms=platforms,
    )


def _orchestrator(
    llm: StubLLMClient | None = None,
    image: StubImageClient | None = None,
) -> CampaignOrchestrator:
    llm = llm or StubLLMClient()
    return CampaignOrchestrator(
        strategy=StrategyAgent(llm),
        copywriter=CopywriterAgent(llm),
        visual=VisualAgent(llm),
        reviewer=ReviewerAgent(llm),
        optimizer=OptimizerAgent(llm),
        composer=AssetComposer(image or StubImageClient(), max_concurrent=2),
    )


def _context_with_assets(platforms: list[str]) -> CampaignContext:
    ctx = CampaignContext(request=_request(platforms))
    ctx.copy = CopyOutput(headline="测试标题", sub_headline="副标题", cta="立即了解")
    ctx.visual = VisualOutput(image_prompt="原始提示词", negative_prompt="低质量", layout="居中")
    return ctx


class TestOrchestrator:
    async def test_runs_agents_in_declared_order(self) -> None:
        result = await _orchestrator().run(_request(["小红书", "抖音", "电商主图"]))
        assert [step.agent for step in result.steps] == [
            "strategy",
            "copywriter",
            "visual",
            "reviewer",
            "optimizer",
        ]

    async def test_produces_one_asset_per_platform(self) -> None:
        result = await _orchestrator().run(_request(["小红书", "抖音", "电商主图"]))
        assert list(result.assets) == ["小红书", "抖音", "电商主图"]
        assert result.assets["小红书"].size == "1024x1536"
        assert result.assets["电商主图"].size == "1024x1024"

    async def test_step_outputs_are_recorded(self) -> None:
        result = await _orchestrator().run(_request(["小红书"]))
        by_name = {step.agent: step for step in result.steps}
        assert by_name["strategy"].output["positioning"]
        assert by_name["reviewer"].output["overall_score"] == 84
        assert all(step.degraded is False for step in result.steps)
        assert result.warnings == []

    async def test_pipeline_completes_even_if_llm_is_down(self) -> None:
        """模型全挂时仍然要产出可用结果，只是标记为降级。"""
        result = await _orchestrator(llm=StubLLMClient(error=LLMError("模拟服务不可用"))).run(
            _request(["小红书", "抖音"])
        )

        assert len(result.assets) == 2
        assert all(step.degraded for step in result.steps)
        assert len(result.warnings) == 5
        assert result.assets["小红书"].image.status == "demo"
        assert result.review.overall_score == 84

    async def test_reports_duration(self) -> None:
        result = await _orchestrator().run(_request(["小红书"]))
        assert result.duration_ms >= 0

    async def test_low_score_runs_one_optimized_candidate(self) -> None:
        llm = StubLLMClient(
            responses=[
                {},
                {},
                {},
                {"overall_score": 60, "dimensions": {}},
                {"optimized_prompt": "optimized candidate prompt"},
                {},
                {},
                {"overall_score": 82, "dimensions": {}},
            ]
        )
        image = StubImageClient()
        orchestrator = _orchestrator(llm=llm, image=image)

        result = await orchestrator.run(_request(["小红书"]))

        assert result.iteration_count == 1
        assert result.selected_iteration == 1
        assert result.review.overall_score == 82
        assert result.iteration_history[0]["headline"]
        assert result.iteration_history[1]["visual_prompt"] == "optimized candidate prompt"
        assert image.requests[0].prompt != image.requests[1].prompt
        assert image.requests[1].prompt == "optimized candidate prompt"

    async def test_threshold_skip_records_initial_version(self) -> None:
        orchestrator = CampaignOrchestrator(
            strategy=StrategyAgent(StubLLMClient()),
            copywriter=CopywriterAgent(StubLLMClient()),
            visual=VisualAgent(StubLLMClient()),
            reviewer=ReviewerAgent(StubLLMClient()),
            optimizer=OptimizerAgent(StubLLMClient()),
            composer=AssetComposer(StubImageClient()),
            optimization_score_threshold=84,
        )

        result = await orchestrator.run(_request(["小红书"]))

        assert result.iteration_count == 0
        assert result.selected_iteration == 0
        assert result.iteration_history[0]["iteration"] == 0
        assert result.iteration_history[0]["score"] == 84
        assert result.iteration_history[0]["selected"] is True


class TestComposer:
    async def test_sends_one_request_per_platform(self) -> None:
        image = StubImageClient()
        ctx = _context_with_assets(["小红书", "抖音", "电商主图"])
        assets = await AssetComposer(image, max_concurrent=2).compose(ctx)

        assert len(image.requests) == 3
        assert {request.platform for request in image.requests} == {"小红书", "抖音", "电商主图"}
        assert set(assets) == {"小红书", "抖音", "电商主图"}

    async def test_prefers_optimized_prompt(self) -> None:
        image = StubImageClient()
        ctx = _context_with_assets(["小红书"])
        ctx.optimization = OptimizationOutput(optimized_prompt="优化后的提示词")

        assets = await AssetComposer(image).compose(ctx)

        assert image.requests[0].prompt == "优化后的提示词"
        assert assets["小红书"].visual_prompt == "优化后的提示词"

    async def test_falls_back_to_visual_prompt(self) -> None:
        image = StubImageClient()
        ctx = _context_with_assets(["小红书"])
        await AssetComposer(image).compose(ctx)
        assert image.requests[0].prompt == "原始提示词"

    async def test_empty_optimized_prompt_is_ignored(self) -> None:
        image = StubImageClient()
        ctx = _context_with_assets(["小红书"])
        ctx.optimization = OptimizationOutput(optimized_prompt="   ")
        await AssetComposer(image).compose(ctx)
        assert image.requests[0].prompt == "原始提示词"

    async def test_resolves_platform_copy_by_alias(self) -> None:
        """模型可能用英文键名返回分平台文案。"""
        ctx = _context_with_assets(["小红书"])
        ctx.copy = CopyOutput(platform_copy={"xiaohongshu": "英文键文案"}, sub_headline="副标题")

        assets = await AssetComposer(StubImageClient()).compose(ctx)

        assert assets["小红书"].copy_text == "英文键文案"

    async def test_falls_back_to_sub_headline(self) -> None:
        ctx = _context_with_assets(["小红书"])
        ctx.copy = CopyOutput(platform_copy={"完全无关的平台": "x"}, sub_headline="副标题")

        assets = await AssetComposer(StubImageClient()).compose(ctx)

        assert assets["小红书"].copy_text == "副标题"

    async def test_passes_title_limit_as_data(self) -> None:
        ctx = _context_with_assets(["电商主图"])
        assets = await AssetComposer(StubImageClient()).compose(ctx)
        assert assets["电商主图"].title_max_chars == 12

    async def test_survives_image_failure(self) -> None:
        ctx = _context_with_assets(["小红书", "抖音"])
        image = StubImageClient(status="failed", error="接口返回 500")

        assets = await AssetComposer(image).compose(ctx)

        assert len(assets) == 2  # 单平台失败没有拖垮整批
        assert all(asset.image.status == "failed" for asset in assets.values())
        assert any("图像生成失败" in warning for warning in ctx.warnings)

    async def test_survives_image_client_raising(self) -> None:
        """即便图像客户端违约抛异常，也必须收敛成单平台失败。"""
        ctx = _context_with_assets(["小红书", "抖音"])
        image = StubImageClient(raise_error=RuntimeError("客户端内部崩溃"))

        assets = await AssetComposer(image).compose(ctx)

        assert len(assets) == 2
        assert all(asset.image.status == "failed" for asset in assets.values())
        assert all(asset.image.fallback_image_url for asset in assets.values())


class TestCtaResolution:
    """CTA 的兜底顺序：文案 Agent 给的 → 品牌档案的默认 CTA → 通用兜底。

    中间那一级此前只存在于文案 Agent 的**兜底数据**里，所以模型正常返回
    但 cta 是空串时，品牌默认 CTA 会被跳过、直接落到「立即了解」。
    这里把顺序钉在真正决定 CTA 的地方（Composer）。
    """

    def _ctx(self, default_cta: str) -> CampaignContext:
        return CampaignContext(
            request=CampaignRequest(
                product_name="轻量便携咖啡杯",
                product_info="一款适合通勤的保温咖啡杯产品信息。",
                target_audience="城市白领",
                platforms=["小红书"],
                brand_profile=BrandProfile(default_cta=default_cta),
            )
        )

    def _image_request(self, *, copy_cta: str, default_cta: str = ""):
        from app.platforms.specs import resolve_platform

        composer = AssetComposer(StubImageClient())
        return composer._image_request(
            resolve_platform("小红书"),
            CopyOutput(headline="标题", sub_headline="副标题", cta=copy_cta),
            VisualOutput(image_prompt="提示词", negative_prompt="低质量", layout="居中"),
            "提示词",
            self._ctx(default_cta),
        )

    def test_copywriter_cta_wins(self) -> None:
        assert self._image_request(copy_cta="马上抢", default_cta="去逛逛").cta == "马上抢"

    def test_brand_default_is_used_when_copy_has_none(self) -> None:
        assert self._image_request(copy_cta="", default_cta="去逛逛").cta == "去逛逛"

    def test_generic_fallback_when_nothing_is_declared(self) -> None:
        assert self._image_request(copy_cta="", default_cta="").cta == "立即了解"

    def test_blank_strings_count_as_empty(self) -> None:
        assert self._image_request(copy_cta="   ", default_cta="  ").cta == "立即了解"

    async def test_platform_asset_reuses_the_same_cta(self) -> None:
        """图上画的字与接口返回的字段必须一致，不能各算一次。"""
        ctx = self._ctx("去逛逛")
        ctx.copy = CopyOutput(headline="标题", sub_headline="副标题", cta="")
        ctx.visual = VisualOutput(image_prompt="提示词", negative_prompt="低质量", layout="居中")

        assets = await AssetComposer(StubImageClient()).compose(ctx)

        assert assets["小红书"].cta == "去逛逛"

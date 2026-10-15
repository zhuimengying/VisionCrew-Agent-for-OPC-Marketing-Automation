"""图文评审的单元测试。

评审的价值全在「判得对不对」上，所以用例集中在阈值边界：
字够不够大、对比度够不够、关键文案在不在图上、以及各种不可用时
是否如实降级而不是编造分数。
"""

from __future__ import annotations

import pytest

from app.models.assets import ImageAsset, PlatformAsset
from app.models.campaign import CampaignRequest
from app.models.context import CampaignContext
from app.models.vision import OCRResult, TextRegion
from app.pipeline.vision_review import (
    VisionReviewer,
    _normalize,
    _similarity,
    expected_phrases,
)
from tests.fakes import StubOCRClient, make_region

_DEMO_IMAGE = "data:image/png;base64,AAAA"


# ----------------------------------------------------------------------
# 构造辅助
# ----------------------------------------------------------------------
def make_context(product_name: str = "轻量便携咖啡杯") -> CampaignContext:
    return CampaignContext(
        request=CampaignRequest(
            product_name=product_name,
            product_info="316 不锈钢内胆，保温 12 小时，杯身仅 230 克。",
            target_audience="通勤与露营人群",
            platforms=["小红书"],
        )
    )


def make_asset(
    platform: str = "小红书",
    *,
    headline: str = "限时五折",
    cta: str = "立即购买",
    image_url: str | None = _DEMO_IMAGE,
    fallback_url: str | None = None,
    image_status: str | None = None,
) -> PlatformAsset:
    status = image_status or ("success" if image_url else "failed")
    return PlatformAsset(
        platform=platform,
        size="1024x1536",
        headline=headline,
        copy_text="正文内容",
        cta=cta,
        image=ImageAsset(
            status=status,
            image_url=image_url,
            source="demo",
            fallback_image_url=fallback_url,
        ),
    )


def ok_result(*regions: TextRegion) -> OCRResult:
    return OCRResult(status="ok", backend="stub", regions=list(regions))


# ----------------------------------------------------------------------
# 文本比对
# ----------------------------------------------------------------------
class TestNormalize:
    def test_strips_punctuation_and_spaces(self) -> None:
        assert _normalize("限时五折，立即购买！") == "限时五折立即购买"

    def test_case_folds_latin(self) -> None:
        assert _normalize("Buy Now") == "buynow"

    def test_handles_none(self) -> None:
        assert _normalize(None) == ""


class TestSimilarity:
    def test_exact_substring_is_perfect(self) -> None:
        assert _similarity("限时五折", "本期限时五折开抢") == 1.0

    def test_unrelated_text_scores_low(self) -> None:
        assert _similarity("限时五折", "完全无关的另一句话") < 0.4

    def test_truncated_text_gets_partial_credit(self) -> None:
        """标题被截断应扣分而不是判零——这才是「截掉了多少」的度量。"""
        full = _normalize("轻量便携咖啡杯让好产品自己会说话")
        truncated = _normalize("轻量便携咖啡杯让好产品")
        ratio = _similarity(full, truncated)
        assert 0.4 < ratio < 1.0

    def test_empty_needle_is_perfect(self) -> None:
        assert _similarity("", "任意") == 1.0


class TestExpectedPhrases:
    def test_collects_product_headline_and_cta(self) -> None:
        labels = [label for label, _ in expected_phrases(make_asset(), "轻量便携咖啡杯")]
        assert labels == ["产品名", "标题", "行动号召"]

    def test_skips_blanks(self) -> None:
        asset = make_asset(headline="", cta="")
        assert [label for label, _ in expected_phrases(asset, "咖啡杯")] == ["产品名"]

    def test_deduplicates_repeated_text(self) -> None:
        """产品名与标题经常写成同一句，只该算一次。"""
        asset = make_asset(headline="轻量便携咖啡杯")
        assert len(expected_phrases(asset, "轻量便携咖啡杯")) == 2  # 产品名 + 行动号召

    def test_returns_empty_without_any_text(self) -> None:
        assert expected_phrases(make_asset(headline="", cta=""), "") == []


# ----------------------------------------------------------------------
# 可读性
# ----------------------------------------------------------------------
class TestReadability:
    def _reviewer(self, **kwargs: object) -> VisionReviewer:
        defaults: dict[str, object] = {
            "min_font_ratio": 0.02,
            "min_contrast": 3.0,
        }
        defaults.update(kwargs)
        return VisionReviewer(StubOCRClient(), **defaults)  # type: ignore[arg-type]

    def test_clean_image_scores_full(self) -> None:
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(make_region("标题", height_ratio=0.06, contrast=9.0))
        )
        assert report.available is True
        assert report.score == 100
        assert report.issues == []
        assert report.region_count == 1

    def test_small_font_is_flagged(self) -> None:
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(make_region("标题", height_ratio=0.008, contrast=9.0))
        )
        assert report.score < 100
        assert any("字号" in issue for issue in report.issues)
        assert report.min_height_ratio == pytest.approx(0.008)

    def test_low_contrast_is_flagged(self) -> None:
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(make_region("标题", height_ratio=0.06, contrast=1.4))
        )
        assert report.score < 100
        assert any("对比度" in issue for issue in report.issues)

    def test_text_touching_edge_is_flagged(self) -> None:
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(make_region("标题", height_ratio=0.06, contrast=9.0, near_edge=True))
        )
        assert report.has_edge_risk is True
        assert any("裁切" in issue for issue in report.issues)

    def test_multiple_problems_stack(self) -> None:
        """三项都出问题时要累计扣分，不能只报一条。"""
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(make_region("标题", height_ratio=0.005, contrast=1.2, near_edge=True))
        )
        assert report.score == 20  # 100 - 30 - 30 - 20
        assert len(report.issues) == 3

    def test_thresholds_are_configurable(self) -> None:
        strict = self._reviewer(min_font_ratio=0.10)._readability(
            ok_result(make_region("标题", height_ratio=0.06, contrast=9.0))
        )
        assert strict.score < 100

    def test_worst_region_decides(self) -> None:
        """只要有一块字看不清，整体就该被判不合格。"""
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(
                make_region("标题", height_ratio=0.06, contrast=9.0),
                make_region("脚注", height_ratio=0.004, contrast=1.1),
            )
        )
        assert report.score < 100
        assert report.region_count == 2

    def test_no_text_found_scores_zero(self) -> None:
        """识别成功但一个字都没有——对营销图来说这本身就是问题。"""
        reviewer = self._reviewer()
        report = reviewer._readability(ok_result())
        assert report.available is True
        assert report.score == 0
        assert any("未识别到任何文字" in issue for issue in report.issues)

    def test_ocr_not_ok_marks_unavailable(self) -> None:
        reviewer = self._reviewer()
        for status in ("unavailable", "failed"):
            report = reviewer._readability(OCRResult(status=status))  # type: ignore[arg-type]
            assert report.available is False

    def test_missing_contrast_does_not_crash(self) -> None:
        """后端不返回坐标时没有对比度可用，不能因此报错。"""
        reviewer = self._reviewer()
        report = reviewer._readability(
            ok_result(TextRegion(text="标题", confidence=0.9, height_ratio=0.0))
        )
        assert report.available is True
        assert report.min_contrast_ratio is None


# ----------------------------------------------------------------------
# 图文一致性
# ----------------------------------------------------------------------
class TestConsistency:
    def _reviewer(self, **kwargs: object) -> VisionReviewer:
        defaults: dict[str, object] = {"match_threshold": 0.6}
        defaults.update(kwargs)
        return VisionReviewer(StubOCRClient(), **defaults)  # type: ignore[arg-type]

    def test_all_present_scores_full(self) -> None:
        reviewer = self._reviewer()
        report = reviewer._consistency(
            make_asset(),
            make_context(),
            ["轻量便携咖啡杯", "限时五折", "立即购买"],
        )
        assert report.available is True
        assert report.score == 100
        assert report.missing == []
        assert report.coverage == pytest.approx(1.0)

    def test_missing_headline_is_flagged(self) -> None:
        """标题没上到图上——这正是本功能要抓的问题。"""
        reviewer = self._reviewer()
        report = reviewer._consistency(
            make_asset(),
            make_context(),
            ["轻量便携咖啡杯", "立即购买"],
        )
        assert report.score < 100
        assert any("标题" in item for item in report.missing)
        assert any("未完整出现" in issue for issue in report.issues)

    def test_empty_ocr_text_means_nothing_matched(self) -> None:
        reviewer = self._reviewer()
        report = reviewer._consistency(make_asset(), make_context(), [])
        assert report.score == 0
        assert len(report.missing) == 3

    def test_truncated_headline_gets_partial_score(self) -> None:
        reviewer = self._reviewer()
        asset = make_asset(headline="轻量便携咖啡杯让好产品自己会说话")
        report = reviewer._consistency(
            asset,
            make_context(),
            ["轻量便携咖啡杯让好产品"],  # 图里被截断了
        )
        assert 0 < report.score < 100

    def test_punctuation_differences_are_ignored(self) -> None:
        """OCR 认不出标点是常态，不该因此扣分。"""
        reviewer = self._reviewer()
        report = reviewer._consistency(
            make_asset(headline="限时五折"),
            make_context(),
            ["限时五折，立即购买！", "轻量便携咖啡杯"],
        )
        assert report.score == 100

    def test_no_comparable_phrases_marks_unavailable(self) -> None:
        """产品名/标题/CTA 全为空时没什么可核对的，应报「未评」而不是 0 分。"""
        reviewer = self._reviewer()
        # 只给空白产品名：它会被 _normalize 视为空，于是三项期望全部落空
        blank_ctx = make_context(" ")
        report = reviewer._consistency(make_asset(headline="", cta=""), blank_ctx, ["任意文字"])
        assert report.available is False


# ----------------------------------------------------------------------
# 汇总与整体流程
# ----------------------------------------------------------------------
class TestVisionReviewerReview:
    async def test_disabled_returns_empty_report(self) -> None:
        reviewer = VisionReviewer(StubOCRClient(), enabled=False)
        ctx = make_context()
        assets = {"小红书": make_asset()}
        review = await reviewer.review(ctx, assets)

        assert review.platforms == {}
        assert review.ocr_available is False
        assert assets["小红书"].vision is None

    async def test_no_assets_returns_empty_report(self) -> None:
        reviewer = VisionReviewer(StubOCRClient())
        assert (await reviewer.review(make_context(), {})).platforms == {}

    async def test_unavailable_backend_marks_every_platform(self) -> None:
        """后端不可用要如实标记，而不是给一堆 0 分让人以为图片很差。"""
        reviewer = VisionReviewer(StubOCRClient(available=False))
        ctx = make_context()
        assets = {"小红书": make_asset("小红书"), "抖音": make_asset("抖音")}
        review = await reviewer.review(ctx, assets)

        assert review.ocr_available is False
        assert set(review.platforms) == {"小红书", "抖音"}
        for value in review.platforms.values():
            assert value.ocr == "unavailable"
            assert value.score == 0
        assert assets["小红书"].vision is not None
        assert any("图文评审已跳过" in item for item in ctx.warnings)

    async def test_happy_path_sets_asset_vision(self) -> None:
        ocr = StubOCRClient(
            regions=[
                make_region("轻量便携咖啡杯", height_ratio=0.06, contrast=9.0),
                make_region("限时五折", height_ratio=0.05, contrast=8.0),
                make_region("立即购买", height_ratio=0.04, contrast=7.0),
            ]
        )
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        assets = {"小红书": make_asset()}
        review = await reviewer.review(ctx, assets)

        assert review.ocr_available is True
        assert review.overall_score == 100
        assert review.readability_score == 100
        assert review.consistency_score == 100
        assert review.issues == []

        report = assets["小红书"].vision
        assert report is not None
        assert report.ocr == "ok"
        assert report.texts == ["轻量便携咖啡杯", "限时五折", "立即购买"]
        assert ocr.requests[0].platform == "小红书"

    async def test_problems_become_warnings(self) -> None:
        """本版前端不展示图文评审区块，问题要借 warnings 透出去。"""
        ocr = StubOCRClient(regions=[make_region("别的字", height_ratio=0.003, contrast=1.1)])
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        await reviewer.review(ctx, {"小红书": make_asset()})

        assert ctx.warnings, "出现了问题却没有产生任何警告"
        assert any("图文评审" in item for item in ctx.warnings)

    async def test_warning_count_is_capped(self) -> None:
        """每个平台都可能有多条问题，不能把 warnings 刷爆。"""
        ocr = StubOCRClient(
            regions=[make_region("别的字", height_ratio=0.003, contrast=1.1, near_edge=True)]
        )
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        assets = {name: make_asset(name) for name in ("A", "B", "C", "D", "E")}
        await reviewer.review(ctx, assets)

        vision_warnings = [item for item in ctx.warnings if "图文评审" in item]
        assert 0 < len(vision_warnings) <= 4

    async def test_platform_without_image_is_marked(self) -> None:
        reviewer = VisionReviewer(StubOCRClient())
        ctx = make_context()
        assets = {"小红书": make_asset(image_url=None, fallback_url=None)}
        review = await reviewer.review(ctx, assets)

        assert review.platforms == {}
        assert assets["小红书"].vision is None

    async def test_demo_image_is_reviewed(self) -> None:
        """内置演示图也应调用 OCR，方便验证图文检查链路。"""
        ocr = StubOCRClient(regions=[make_region("轻量便携咖啡杯", height_ratio=0.06, contrast=9.0)])
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        assets = {"小红书": make_asset(image_status="demo")}
        review = await reviewer.review(ctx, assets)

        assert review.platforms["小红书"].ocr == "ok"
        assert assets["小红书"].vision is not None
        assert ocr.requests[0].image_url == _DEMO_IMAGE
        assert any("图文评审" in warning for warning in ctx.warnings)

    async def test_failed_image_reviews_fallback(self) -> None:
        """失败时的回退图也可做文字检查，但不冒充成功生成。"""
        ocr = StubOCRClient(regions=[make_region("轻量便携咖啡杯")])
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        assets = {"小红书": make_asset(image_url=None, fallback_url=_DEMO_IMAGE)}
        review = await reviewer.review(ctx, assets)

        assert review.platforms["小红书"].ocr == "ok"
        assert assets["小红书"].vision is not None
        assert ocr.requests[0].image_url == _DEMO_IMAGE

    async def test_client_exception_is_contained(self) -> None:
        """替身违反「不抛异常」的约定时，评审也必须收敛而不是炸掉整次生成。"""
        ocr = StubOCRClient(raise_error=RuntimeError("引擎崩了"))
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        assets = {"小红书": make_asset()}
        review = await reviewer.review(ctx, assets)

        assert review.platforms["小红书"].ocr == "failed"
        assert "引擎崩了" in (review.platforms["小红书"].ocr_error or "")
        assert review.ocr_available is False

    async def test_overall_score_ignores_failed_platforms(self) -> None:
        """识别失败的平台不该以 0 分参与均值，否则会把总分拉垮。"""
        ocr = StubOCRClient(
            regions=[
                make_region("轻量便携咖啡杯", height_ratio=0.06, contrast=9.0),
                make_region("限时五折", height_ratio=0.06, contrast=9.0),
                make_region("立即购买", height_ratio=0.06, contrast=9.0),
            ]
        )
        reviewer = VisionReviewer(ocr)
        ctx = make_context()
        assets = {
            "小红书": make_asset("小红书"),
            "抖音": make_asset("抖音", image_url=None, fallback_url=None),
        }
        review = await reviewer.review(ctx, assets)

        assert "抖音" not in review.platforms
        assert review.overall_score == 100

    async def test_ocr_backend_is_reported(self) -> None:
        reviewer = VisionReviewer(StubOCRClient(backend="rapidocr"))
        review = await reviewer.review(make_context(), {"小红书": make_asset()})
        assert review.ocr_backend == "rapidocr"

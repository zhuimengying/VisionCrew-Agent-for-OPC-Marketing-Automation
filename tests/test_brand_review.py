"""品牌一致性评分的单元测试。

三个维度各自的边界，以及「没声明就别给分」这条原则。

**品牌色那一项必须用合成图来验伪。** 演示渲染器会把声明的品牌色真的画进
CTA 底色，所以在演示模式下这一项永远通过 —— 拿演示图去测，等于在测
「我们自己画的东西有没有照着自己说的画」。要证明它真的在读像素，
就得喂一张明确不含该颜色的图。
"""

from __future__ import annotations

from pathlib import Path

import httpx
import numpy as np
import pytest

from app.models.assets import ImageAsset, PlatformAsset
from app.models.brand import BrandConsistency
from app.models.campaign import BrandProfile, CampaignRequest
from app.models.context import CampaignContext
from app.pipeline.brand_review import (
    BrandReviewer,
    asset_review_text,
    color_presence_ratio,
)

#: 演示渲染器的默认 CTA 底色，同时也是这里最常用的品牌色
_BRAND_COLOR = "#b04a1c"
_BRAND_RGB = (176, 74, 28)


# ----------------------------------------------------------------------
# 构造辅助
# ----------------------------------------------------------------------
def make_ctx(
    *,
    colors: list[str] | None = None,
    forbidden: list[str] | None = None,
    preferred: list[str] | None = None,
    product_name: str = "轻量便携咖啡杯",
) -> CampaignContext:
    return CampaignContext(
        request=CampaignRequest(
            product_name=product_name,
            product_info="316 不锈钢内胆，保温 12 小时，杯身仅 230 克。",
            target_audience="通勤与露营人群",
            platforms=["小红书"],
            brand_profile=BrandProfile(
                name="山野咖啡",
                colors=colors or [],
                forbidden_words=forbidden or [],
                preferred_words=preferred or [],
            ),
        )
    )


def make_asset(
    platform: str = "小红书",
    *,
    headline: str = "限时五折",
    copy: str = "通勤防漏，轻便保温。",
    cta: str = "立即购买",
    image_url: str | None = None,
    fallback_url: str | None = None,
) -> PlatformAsset:
    return PlatformAsset(
        platform=platform,
        size="1024x1024",
        headline=headline,
        copy_text=copy,
        cta=cta,
        visual_prompt="",
        image=ImageAsset(
            status="demo" if image_url else "failed",
            image_url=image_url,
            source="demo",
            fallback_image_url=fallback_url,
        ),
    )


def write_png(directory: Path, name: str, color: tuple[int, int, int]) -> str:
    from PIL import Image

    directory.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(directory / name)
    return f"/generated/{name}"


def check_of(report: BrandConsistency, key: str):
    for item in report.checks:
        if item.key == key:
            return item
    raise AssertionError(f"报告里没有 {key}：{[c.key for c in report.checks]}")


@pytest.fixture
async def http():
    client = httpx.AsyncClient()
    try:
        yield client
    finally:
        await client.aclose()


# ----------------------------------------------------------------------
# 像素判定
# ----------------------------------------------------------------------
class TestColorPresenceRatio:
    def _solid(self, rgb: tuple[int, int, int], size: int = 100) -> np.ndarray:
        return np.full((size, size, 3), rgb, dtype=np.uint8)

    def test_exact_color_is_full_coverage(self) -> None:
        assert color_presence_ratio(self._solid(_BRAND_RGB), _BRAND_RGB) == 1.0

    def test_unrelated_color_is_zero(self) -> None:
        assert color_presence_ratio(self._solid((0, 0, 255)), _BRAND_RGB) == 0.0

    def test_partial_area_matches_its_fraction(self) -> None:
        image = np.full((100, 100, 3), 255, dtype=np.uint8)
        image[40:60, :] = _BRAND_RGB  # 恰好 20%

        assert color_presence_ratio(image, _BRAND_RGB, step=1) == pytest.approx(0.2)

    def test_sampling_step_does_not_change_the_verdict(self) -> None:
        """抽样是为了省 CPU，不能改变结论。"""
        image = np.full((100, 100, 3), 255, dtype=np.uint8)
        image[40:60, :] = _BRAND_RGB

        assert color_presence_ratio(image, _BRAND_RGB, step=4) == pytest.approx(0.2)

    def test_distance_threshold_is_respected(self) -> None:
        """距离阈值要真的起作用：明显不同的深浅色不该算命中。"""
        # (255,0,0) 与 (200,20,20) 的欧氏距离约 67 > 默认 48
        assert color_presence_ratio(self._solid((255, 0, 0)), (200, 20, 20)) == 0.0
        # 距离 30 以内应当命中
        assert color_presence_ratio(self._solid((176, 74, 28)), (180, 80, 30)) == 1.0

    def test_empty_image_scores_zero(self) -> None:
        assert color_presence_ratio(np.zeros((0, 0, 3), dtype=np.uint8), _BRAND_RGB) == 0.0


# ----------------------------------------------------------------------
# 禁用词
# ----------------------------------------------------------------------
class TestForbiddenWords:
    async def test_not_declared_is_not_scored(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(make_ctx(), {"小红书": make_asset()})

        check = check_of(report, "forbidden_words")
        assert check.available is False
        assert "未声明" in check.detail

    async def test_clean_copy_scores_full(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(forbidden=["内部代号", "绝对"]),
            {"小红书": make_asset()},
        )

        check = check_of(report, "forbidden_words")
        assert check.available is True
        assert check.score == 100
        assert check.issues == []

    async def test_each_platform_with_a_hit_costs_points(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(forbidden=["轻量便携"]),
            {
                "小红书": make_asset("小红书", headline="轻量便携咖啡杯"),
                "抖音": make_asset("抖音", headline="轻量便携咖啡杯"),
            },
        )

        check = check_of(report, "forbidden_words")
        assert check.score == 20  # 100 - 40 × 2
        assert len(check.issues) == 2
        assert any("小红书" in issue for issue in check.issues)

    async def test_score_never_goes_negative(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(forbidden=["轻量便携"]),
            {name: make_asset(name, headline="轻量便携") for name in "ABCDE"},
        )
        assert check_of(report, "forbidden_words").score == 0

    async def test_checks_copy_and_cta_not_only_headline(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(forbidden=["立即购买"]),  # 只出现在 cta 里
            {"小红书": make_asset()},
        )
        assert check_of(report, "forbidden_words").score < 100


# ----------------------------------------------------------------------
# 偏好词
# ----------------------------------------------------------------------
class TestPreferredWords:
    async def test_not_declared_is_not_scored(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(make_ctx(), {"小红书": make_asset()})
        assert check_of(report, "preferred_words").available is False

    async def test_full_coverage_scores_full(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(preferred=["通勤", "保温"]),
            {"小红书": make_asset(copy="通勤防漏，轻便保温。")},
        )
        assert check_of(report, "preferred_words").score == 100

    async def test_partial_coverage_is_proportional(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(preferred=["通勤", "匠心工艺", "手作温度", "限量"]),
            {"小红书": make_asset(copy="通勤防漏。")},
        )
        assert check_of(report, "preferred_words").score == 25

    async def test_missing_words_are_listed(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(preferred=["匠心工艺"]),
            {"小红书": make_asset(copy="通勤防漏。")},
        )
        check = check_of(report, "preferred_words")
        assert check.score == 0
        assert any("匠心工艺" in issue for issue in check.issues)

    async def test_coverage_is_campaign_wide_not_per_platform(self, tmp_path: Path, http) -> None:
        """偏好词是品牌层面的诉求，不该要求每个平台都出现每个词。"""
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(preferred=["通勤", "保温"]),
            {
                "小红书": make_asset("小红书", copy="通勤场景。"),
                "抖音": make_asset("抖音", copy="保温 12 小时。"),
            },
        )
        assert check_of(report, "preferred_words").score == 100


# ----------------------------------------------------------------------
# 品牌色（必须用合成图验伪）
# ----------------------------------------------------------------------
class TestBrandColor:
    async def test_not_declared_is_not_scored(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(make_ctx(), {"小红书": make_asset()})
        assert check_of(report, "brand_color").available is False

    async def test_invalid_color_string_is_not_scored(self, tmp_path: Path, http) -> None:
        """品牌色写错不该报错，也不该编一个分数。"""
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(
            make_ctx(colors=["不是颜色", "#12345"]),
            {"小红书": make_asset()},
        )
        check = check_of(report, "brand_color")
        assert check.available is False
        assert "未声明合法" in check.detail

    async def test_detects_declared_color_in_pixels(self, tmp_path: Path, http) -> None:
        url = write_png(tmp_path, "branded.png", _BRAND_RGB)
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR]),
            {"小红书": make_asset(image_url=url)},
        )

        check = check_of(report, "brand_color")
        assert check.available is True
        assert check.score == 100
        assert check.issues == []

    async def test_flags_image_without_the_brand_color(self, tmp_path: Path, http) -> None:
        """**这一条才是真凭据**：喂一张明确不含品牌色的图，必须被判为未检出。

        演示渲染器会把声明的品牌色画进 CTA 底色，所以演示图永远通过；
        只有这种合成图能证明这一项真的在读像素，而不是恒真。
        """
        url = write_png(tmp_path, "plain.png", (255, 255, 255))
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR]),
            {"小红书": make_asset(image_url=url)},
        )

        check = check_of(report, "brand_color")
        assert check.score == 0
        assert any("未检出品牌色" in issue for issue in check.issues)

    async def test_partial_platform_coverage(self, tmp_path: Path, http) -> None:
        branded = write_png(tmp_path, "yes.png", _BRAND_RGB)
        plain = write_png(tmp_path, "no.png", (255, 255, 255))
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR]),
            {
                "小红书": make_asset("小红书", image_url=branded),
                "抖音": make_asset("抖音", image_url=plain),
            },
        )

        assert check_of(report, "brand_color").score == 50

    async def test_reviews_fallback_image_when_generation_failed(
        self, tmp_path: Path, http
    ) -> None:
        """生成失败时使用者看到的是占位图，那就评它。"""
        url = write_png(tmp_path, "fallback.png", _BRAND_RGB)
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR]),
            {"小红书": make_asset(image_url=None, fallback_url=url)},
        )

        assert check_of(report, "brand_color").score == 100

    async def test_unreadable_images_make_it_unscored(self, tmp_path: Path, http) -> None:
        """图读不到就如实报「未评」，而不是判它没用品牌色。"""
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR]),
            {"小红书": make_asset(image_url="/generated/不存在.png")},
        )

        check = check_of(report, "brand_color")
        assert check.available is False
        assert "没有可读取的图片" in check.detail

    async def test_one_bad_image_does_not_break_the_others(
        self, tmp_path: Path, http
    ) -> None:
        good = write_png(tmp_path, "good.png", _BRAND_RGB)
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR]),
            {
                "小红书": make_asset("小红书", image_url=good),
                "抖音": make_asset("抖音", image_url="/generated/坏了.png"),
            },
        )

        assert check_of(report, "brand_color").score == 100


# ----------------------------------------------------------------------
# 汇总
# ----------------------------------------------------------------------
class TestOverall:
    async def test_no_constraints_means_not_reviewed(self, tmp_path: Path, http) -> None:
        """档案里什么都没声明 ≠ 品牌一致性满分。"""
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        report = await reviewer.review(make_ctx(), {"小红书": make_asset()})

        assert report.available is False
        assert report.score == 0
        assert len(report.checks) == 3  # 三项都如实标为未声明

    async def test_score_is_the_mean_of_available_checks(self, tmp_path: Path, http) -> None:
        plain = write_png(tmp_path, "plain2.png", (255, 255, 255))
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)

        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR], forbidden=["内部代号"], preferred=["通勤"]),
            {"小红书": make_asset(image_url=plain)},
        )

        # 禁用词 100 + 偏好词 100 + 品牌色 0 → 均值 67
        assert report.available is True
        assert report.score == 67

    async def test_disabled_returns_empty_report(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path, enabled=False)
        report = await reviewer.review(
            make_ctx(colors=[_BRAND_COLOR], forbidden=["轻量便携"]),
            {"小红书": make_asset()},
        )

        assert report.available is False
        assert report.checks == []

    async def test_no_assets_returns_empty_report(self, tmp_path: Path, http) -> None:
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        assert (await reviewer.review(make_ctx(colors=[_BRAND_COLOR]), {})).checks == []

    async def test_issues_become_warnings(self, tmp_path: Path, http) -> None:
        """本版前端不展示 brand 区块，问题要借 warnings 透出去。"""
        plain = write_png(tmp_path, "plain3.png", (255, 255, 255))
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        ctx = make_ctx(colors=[_BRAND_COLOR], forbidden=["轻量便携"])

        await reviewer.review(ctx, {"小红书": make_asset(image_url=plain)})

        assert ctx.warnings
        assert all(item.startswith("品牌一致性：") for item in ctx.warnings)

    async def test_warning_count_is_capped(self, tmp_path: Path, http) -> None:
        plain = write_png(tmp_path, "plain4.png", (255, 255, 255))
        reviewer = BrandReviewer(http=http, images_dir=tmp_path)
        ctx = make_ctx(colors=[_BRAND_COLOR], forbidden=["轻量便携"])
        assets = {name: make_asset(name, headline="轻量便携", image_url=plain) for name in "ABCDE"}

        await reviewer.review(ctx, assets)

        assert 0 < len(ctx.warnings) <= 4


# ----------------------------------------------------------------------
# 校对范围
# ----------------------------------------------------------------------
class TestReviewText:
    def test_excludes_visual_prompt(self) -> None:
        """提示词里出现品牌词是**我们自己的输入**。

        拿它算「品牌一致性」等于自己给自己打分：档案里写了什么词，
        提示词里就有什么词，永远命中。
        """
        asset = make_asset(copy="普通文案")
        asset.visual_prompt = "匠心工艺 品牌色 #b04a1c 的海报"

        text = asset_review_text(asset)

        assert "匠心工艺" not in text
        assert "普通文案" in text

    def test_covers_headline_copy_and_cta(self) -> None:
        asset = make_asset(headline="标题词", copy="正文词", cta="按钮词")
        text = asset_review_text(asset)

        assert "标题词" in text
        assert "正文词" in text
        assert "按钮词" in text

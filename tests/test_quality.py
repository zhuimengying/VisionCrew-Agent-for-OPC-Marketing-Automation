"""内容质量提醒的测试。

这里最容易出错的地方是**误报**：一条每次都出现的假警告比没有警告更糟，
因为它会让使用者学会忽略整个 warnings 区域。
"""

from app.models.assets import PlatformAsset
from app.pipeline.quality import check_assets


def make_asset(
    *,
    platform: str = "小红书",
    size: str = "1024x1536",
    title_max_chars: int = 20,
    headline: str = "轻量咖啡杯",
    copy_text: str = "通勤防漏，轻便保温。",
    cta: str = "立即了解",
    visual_prompt: str = "A premium lightweight coffee cup on a clean desk, soft daylight",
) -> PlatformAsset:
    return PlatformAsset(
        platform=platform,
        size=size,
        title_max_chars=title_max_chars,
        headline=headline,
        copy_text=copy_text,
        cta=cta,
        visual_prompt=visual_prompt,
    )


def test_checks_title_limit_and_forbidden_terms() -> None:
    asset = make_asset(
        platform="电商主图",
        size="1024x1024",
        title_max_chars=12,
        headline="这是一个超过十二字的标题内容",
        copy_text="全网第一，内部代号X",
    )

    warnings = check_assets({"电商主图": asset}, forbidden_words=["内部代号X"])

    assert any("标题超过" in warning for warning in warnings)
    assert any("禁用词" in warning for warning in warnings)
    assert any("绝对化" in warning for warning in warnings)


def test_accepts_complete_asset() -> None:
    assert check_assets({"小红书": make_asset()}) == []


class TestVisualPrompt:
    """回归：这一项曾经在真实模型下**必然误报**。

    旧判定是 `product_name not in visual_prompt`，而视觉 Agent 的系统提示词
    明确建议用英文写 image_prompt —— 真实模型照做后，英文提示词里不会有中文
    产品名，于是每次生成都冒出「视觉提示词未明确包含产品名称」。

    演示模式之所以看不出来，是因为兜底提示词恰好把产品名硬拼了进去
    （`Commercial poster for {product_name}, ...`）。
    """

    def test_english_prompt_without_product_name_is_accepted(self) -> None:
        asset = make_asset(
            visual_prompt=(
                "A premium lightweight portable coffee cup, 316 stainless steel "
                "interior visible at the rim, matte terracotta orange exterior, "
                "placed on a clean modern surface, professional advertising style"
            )
        )
        assert check_assets({"小红书": asset}) == []

    def test_empty_prompt_is_flagged(self) -> None:
        """去掉字面匹配之后仍要保留一个真实信号：提示词为空出图会退化。"""
        warnings = check_assets({"小红书": make_asset(visual_prompt="")})
        assert any("视觉提示词为空或过短" in warning for warning in warnings)

    def test_whitespace_only_prompt_is_flagged(self) -> None:
        warnings = check_assets({"小红书": make_asset(visual_prompt="   \n  ")})
        assert any("视觉提示词为空或过短" in warning for warning in warnings)

    def test_short_prompt_is_flagged(self) -> None:
        warnings = check_assets({"小红书": make_asset(visual_prompt="coffee cup")})
        assert any("视觉提示词为空或过短" in warning for warning in warnings)

    def test_realistic_prompt_length_is_not_flagged(self) -> None:
        """真实提示词都在 100 字以上，阈值不能卡到它们。"""
        for prompt in (
            "A premium lightweight portable coffee cup on a wooden desk with morning sunlight",
            "商业海报，产品居中偏右，左侧放标题和三条卖点，底部放行动按钮，清爽可信风格",
        ):
            assert check_assets({"小红书": make_asset(visual_prompt=prompt)}) == []

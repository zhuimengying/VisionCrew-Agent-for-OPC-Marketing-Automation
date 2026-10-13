"""平台规格注册表的测试。

重点是回归两个曾经写错的地方：别名归一化，以及未收录平台被错误合并。
"""

from __future__ import annotations

import pytest

from app.platforms.specs import (
    UNKNOWN_PLATFORM,
    normalize_platforms,
    platform_catalog,
    resolve_platform,
)


class TestResolvePlatform:
    def test_chinese_name(self) -> None:
        item = resolve_platform("小红书")
        assert item.matched is True
        assert item.spec.key == "xiaohongshu"
        assert item.display_name == "小红书"

    @pytest.mark.parametrize("alias", ["xhs", "xiaohongshu", "red", "rednote", "XiaoHongShu"])
    def test_english_and_case_insensitive_aliases(self, alias: str) -> None:
        assert resolve_platform(alias).spec.key == "xiaohongshu"

    def test_surrounding_whitespace_tolerated(self) -> None:
        item = resolve_platform("  抖音  ")
        assert item.matched is True
        assert item.display_name == "抖音"

    def test_unknown_falls_back_to_default_spec(self) -> None:
        item = resolve_platform("知乎")
        assert item.matched is False
        assert item.spec is UNKNOWN_PLATFORM
        # 保留原始名，便于前端展示与用户对照
        assert item.display_name == "知乎"
        assert item.requested_name == "知乎"

    @pytest.mark.parametrize("raw", ["", "   "])
    def test_empty_name_rejected(self, raw: str) -> None:
        with pytest.raises(ValueError):
            resolve_platform(raw)


class TestNormalizePlatforms:
    def test_dedupes_aliases_of_same_platform(self) -> None:
        items = normalize_platforms(["小红书", "xiaohongshu", "XHS"])
        assert len(items) == 1
        assert items[0].display_name == "小红书"

    def test_keeps_distinct_unknown_platforms_separate(self) -> None:
        """回归测试。

        若去重键统一取 spec.key，所有未收录平台都会共享 `__unknown__`
        从而被错误地合并成一个，用户填的两个平台只剩一个。
        """
        items = normalize_platforms(["知乎", "B站"])
        assert len(items) == 2
        assert [item.display_name for item in items] == ["知乎", "B站"]

    def test_preserves_input_order(self) -> None:
        items = normalize_platforms(["电商主图", "小红书", "抖音"])
        assert [item.display_name for item in items] == ["电商主图", "小红书", "抖音"]

    def test_empty_input(self) -> None:
        assert normalize_platforms([]) == []


class TestPlatformCatalog:
    def test_catalog_shape(self) -> None:
        catalog = platform_catalog()
        assert len(catalog) >= 4
        for entry in catalog:
            assert set(entry) >= {"key", "name", "size", "title_max_chars"}
            assert "x" in str(entry["size"])
            assert int(entry["title_max_chars"]) > 0  # type: ignore[arg-type]

    def test_titles_unique(self) -> None:
        names = [entry["name"] for entry in platform_catalog()]
        assert len(names) == len(set(names))


class TestParseSize:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("1024x1536", (1024, 1536)),
            ("512X512", (512, 512)),
            (" 768 x 1024 ", (768, 1024)),
            ("invalid", (1024, 1024)),
            ("", (1024, 1024)),
            ("0x0", (1024, 1024)),
        ],
    )
    def test_parse(self, raw: str, expected: tuple[int, int]) -> None:
        from app.clients.image import parse_size

        assert parse_size(raw) == expected


class TestPlaceholderPng:
    """演示图的回归测试。

    这里从 SVG 换成了 PNG：V0.3 的图文评审靠 OCR 从图里认字，
    而 OCR 只能读位图。图上没有字，可读性与一致性就永远无从计算。
    """

    def test_is_base64_png_data_uri(self) -> None:
        from app.clients.image import render_placeholder_png

        url = render_placeholder_png("小红书", "1024x1536")
        assert url.startswith("data:image/png;base64,")

    def test_pixel_size_matches_request(self) -> None:
        """回归：原来固定 viewBox=1024x1024，竖版图被拉伸变形。"""
        from app.clients.image import render_placeholder_png
        from tests.image_utils import decode_png

        image = decode_png(render_placeholder_png("小红书", "1024x1536"))
        assert image.size == (1024, 1536)

    def test_marketing_copy_is_actually_drawn(self) -> None:
        """文案必须真的画进图里，否则图文一致性评审没有东西可评。

        分两步判：换标题必须换出不同的像素；且画面里确实存在深色文字像素
        （一张只有背景色的图最暗值会很高）。
        """
        from app.clients.image import render_placeholder_png
        from tests.image_utils import darkest_pixel, decode_png

        first = render_placeholder_png("小红书", "1024x1024", headline="限时五折")
        second = render_placeholder_png("小红书", "1024x1024", headline="完全不同的另一句话")
        assert first != second
        assert darkest_pixel(decode_png(first)) < 120

    def test_hostile_platform_name_does_not_crash(self) -> None:
        """平台名来自用户输入。

        改用 Pillow 绘制后不再有 SVG 那种标记注入问题（文字不会被当标签解析），
        但仍必须保证任何输入都不会让渲染炸掉。
        """
        from app.clients.image import render_placeholder_png
        from tests.image_utils import decode_png

        url = render_placeholder_png("<script>alert(1)</script>", "1024x1024")
        assert url.startswith("data:image/png;base64,")
        assert decode_png(url).size == (1024, 1024)

    def test_brand_color_is_used_for_cta(self) -> None:
        """品牌色应影响成图，否则 brand_profile.colors 形同虚设。"""
        from app.clients.image import render_placeholder_png

        default_url = render_placeholder_png("小红书", "1024x1024", cta="立即购买")
        branded_url = render_placeholder_png(
            "小红书", "1024x1024", cta="立即购买", brand_colors=["#1a73e8"]
        )
        assert default_url != branded_url

    def test_invalid_brand_color_is_ignored(self) -> None:
        """品牌色写错不该让整次生成失败。"""
        from app.clients.image import render_placeholder_png

        url = render_placeholder_png("小红书", "1024x1024", brand_colors=["不是颜色", "#12345"])
        assert url.startswith("data:image/png;base64,")

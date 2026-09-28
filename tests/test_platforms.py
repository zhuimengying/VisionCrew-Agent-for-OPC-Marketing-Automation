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


class TestPlaceholderSvg:
    def test_viewbox_matches_requested_size(self) -> None:
        """回归：原实现固定 viewBox=1024x1024，竖版图被拉伸变形。"""
        from urllib.parse import unquote

        from app.clients.image import render_placeholder_svg

        svg = unquote(render_placeholder_svg("小红书", "1024x1536"))
        assert 'viewBox="0 0 1024 1536"' in svg

    def test_platform_name_is_xml_escaped(self) -> None:
        """平台名来自用户输入，必须转义后才能拼进 SVG。"""
        from urllib.parse import unquote

        from app.clients.image import render_placeholder_svg

        svg = unquote(render_placeholder_svg("<script>", "1024x1024"))
        assert "<script>" not in svg
        assert "&lt;script&gt;" in svg

"""`_wrap_text` 折行逻辑的测试。

这是排版里最容易出隐性问题的部分：折行结果不影响任何指标，
但观感差一大截（例如标题末行只剩一个字）。所以单独锁住。
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from app.clients.image import _load_font, _wrap_text


def wrap(text: str, size: int, max_width: int, max_lines: int = 3) -> list[str]:
    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    return _wrap_text(draw, text, _load_font(size), max_width, max_lines=max_lines)


class TestNoOrphanLines:
    """末行只留一两个字是观感事故，必须重新均分。"""

    def test_single_char_last_line_is_balanced(self) -> None:
        # 15 个字，宽度只够放 14 个 → 朴素折行会得到「…12小 / 时」
        lines = wrap("230克轻量随行，保温12小时", 73, 900)
        assert len(lines) == 2, lines
        assert len(lines[1]) >= 5, f"末行过短：{lines}"
        assert "".join(lines) == "230克轻量随行，保温12小时"

    def test_two_char_last_line_is_balanced(self) -> None:
        lines = wrap("轻量便携咖啡杯保温十二小时", 73, 900)
        if len(lines) > 1:
            assert len(lines[-1]) * 2 >= len(lines[-2]), lines

    def test_balanced_result_still_fits_width(self) -> None:
        """重新均分只应让每行更短 —— 否则会把文字挤出画面。"""
        draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        font = _load_font(73)
        lines = wrap("230克轻量随行，保温12小时", 73, 900)
        for line in lines:
            assert draw.textlength(line, font=font) <= 900

    def test_text_is_never_lost(self) -> None:
        text = "230克轻量随行，保温12小时"
        assert "".join(wrap(text, 73, 900)) == text


class TestTruncation:
    """超出 max_lines 上限时截断并加省略号。"""

    def test_long_text_is_truncated_with_ellipsis(self) -> None:
        text = "这是一段非常长的标题" * 6
        lines = wrap(text, 73, 400, max_lines=3)
        assert len(lines) <= 3
        assert lines[-1].endswith("…"), lines

    def test_short_text_is_not_truncated(self) -> None:
        lines = wrap("短标题", 73, 900)
        assert lines == ["短标题"]

    def test_empty_input_returns_empty(self) -> None:
        assert wrap("", 73, 900) == []
        assert wrap("   ", 73, 900) == []

    def test_whitespace_is_collapsed(self) -> None:
        assert wrap("轻量   便携\n咖啡杯", 40, 900) == ["轻量 便携 咖啡杯"]

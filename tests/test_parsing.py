"""LLM 输出容错解析的测试。

这些是最容易在真实环境里出问题的路径：模型多打一句寒暄、
用代码块包一下、或者把数字写成 "84分"。
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from app.models.parsing import Score, StringList, coerce_partial, extract_json_object


class _Demo(BaseModel):
    name: str = ""
    score: Score = 0
    tags: StringList = Field(default_factory=list)


class TestExtractJsonObject:
    def test_plain_object(self) -> None:
        assert extract_json_object('{"a": 1}') == {"a": 1}

    def test_fenced_block(self) -> None:
        assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}

    def test_fenced_without_language(self) -> None:
        assert extract_json_object('```\n{"a": 1}\n```') == {"a": 1}

    def test_surrounded_by_chatter(self) -> None:
        raw = '好的，以下是方案：\n{"a": 1}\n希望有帮助。'
        assert extract_json_object(raw) == {"a": 1}

    def test_braces_inside_string(self) -> None:
        """朴素正则会在字符串里的花括号上出错，这里必须靠配平扫描。"""
        raw = '{"note": "包含 } 和 { 的文字", "b": 2}'
        assert extract_json_object(raw) == {"note": "包含 } 和 { 的文字", "b": 2}

    def test_escaped_quote_inside_string(self) -> None:
        raw = r'{"note": "转义 \" 引号", "b": 2}'
        assert extract_json_object(raw) == {"note": '转义 " 引号', "b": 2}

    def test_nested_object(self) -> None:
        assert extract_json_object('{"outer": {"inner": 1}}') == {"outer": {"inner": 1}}

    @pytest.mark.parametrize("raw", ["", "   ", "完全没有 JSON", "[1, 2, 3]", "null"])
    def test_rejects_non_object(self, raw: str) -> None:
        with pytest.raises(ValueError):
            extract_json_object(raw)


class TestCoercePartial:
    def test_coerces_score_from_chinese_text(self) -> None:
        result = coerce_partial(_Demo, {"score": "84分"}, _Demo())
        assert result.score == 84

    def test_clamps_score_upper_bound(self) -> None:
        assert coerce_partial(_Demo, {"score": 150}, _Demo()).score == 100

    def test_clamps_score_lower_bound(self) -> None:
        assert coerce_partial(_Demo, {"score": -5}, _Demo()).score == 0

    def test_bad_field_falls_back_but_keeps_good_fields(self) -> None:
        """一个字段坏掉不应该让整份结果作废。"""
        fallback = _Demo(name="兜底名", score=10)
        result = coerce_partial(_Demo, {"name": "来自模型", "score": "不是数字"}, fallback)
        assert result.name == "来自模型"
        assert result.score == 10

    def test_splits_newline_separated_list(self) -> None:
        result = coerce_partial(_Demo, {"tags": "第一条\n第二条；第三条"}, _Demo())
        assert result.tags == ["第一条", "第二条", "第三条"]

    def test_wraps_single_string_into_list(self) -> None:
        assert coerce_partial(_Demo, {"tags": "只有一条"}, _Demo()).tags == ["只有一条"]

    def test_missing_field_uses_fallback(self) -> None:
        result = coerce_partial(_Demo, {"name": "x"}, _Demo(score=7))
        assert result.score == 7

    def test_non_dict_returns_fallback(self) -> None:
        fallback = _Demo(name="兜底")
        assert coerce_partial(_Demo, ["not", "a", "dict"], fallback) is fallback

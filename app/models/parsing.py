"""LLM 输出的容错解析。

实践中 LLM 几乎不可能 100% 遵守「只输出 JSON 对象」的指令，常见偏差有三类：

1. 用 ```json 代码块包裹；
2. 前后带寒暄文字（"好的，以下是方案："）；
3. 个别字段类型不符（`"84分"` 而非 `84`、单个字符串而非数组）。

这里的策略是**尽量抢救**而非一票否决：先尝试整对象校验，失败则逐字段校验，
坏字段单独回退到兜底值。于是一次不完美的生成仍然产出可用方案，
而不是让整个请求以 500 结束。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Annotated, Any, TypeVar

from pydantic import BaseModel, BeforeValidator, TypeAdapter, ValidationError

TModel = TypeVar("TModel", bound=BaseModel)

_FENCE_RE = re.compile(r"^\s*```(?:json|JSON)?\s*(?P<body>.*?)\s*```\s*$", re.DOTALL)
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")


# ----------------------------------------------------------------------
# 从原始文本里抠出 JSON 对象
# ----------------------------------------------------------------------
def _find_balanced_object(text: str) -> str | None:
    """扫描出第一个括号配平的 JSON 对象。

    自己写扫描而不是用正则，是因为需要正确处理字符串内部的 `{`/`}`/`\\"`
    ——朴素正则在 `{"a": "含有 } 的文字"}` 上必然出错。
    """
    start = text.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def extract_json_object(raw: str) -> dict[str, Any]:
    """从模型回复中提取 JSON 对象。

    依次尝试：去掉代码围栏后的整体 → 原文整体 → 第一个配平对象。
    全部失败抛出 ValueError，由调用方转成 LLMResponseError。
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("模型返回内容为空")

    stripped = raw.strip()
    candidates: list[str] = []

    fenced = _FENCE_RE.match(stripped)
    if fenced:
        candidates.append(fenced.group("body"))
    candidates.append(stripped)

    balanced = _find_balanced_object(stripped)
    if balanced:
        candidates.append(balanced)

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("模型返回内容中找不到合法的 JSON 对象")


# ----------------------------------------------------------------------
# 宽容的标量/容器类型
# ----------------------------------------------------------------------
def _coerce_score(value: Any) -> int:
    """把 `84`、`"84"`、`"84分"`、`"84.6"` 统一成 0–100 的整数。"""
    if isinstance(value, bool):
        raise ValueError("布尔值不能作为评分")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        matched = _NUMBER_RE.search(value)
        if not matched:
            raise ValueError(f"无法从 {value!r} 中解析出评分")
        number = float(matched.group())
    else:
        raise ValueError(f"不支持的评分类型：{type(value).__name__}")
    return max(0, min(100, int(round(number))))


def _coerce_string_list(value: Any) -> list[str]:
    """把字符串、换行分隔文本或任意序列统一成字符串列表。

    模型经常把「三条卖点」写成一段用换行或分号分隔的文字。

    注意：**空集合是合法值**，不做兜底替换。这一点很关键——
    `coerce_partial` 会把兜底值的每个字段显式回传校验，而兜底值里的
    `Field(default_factory=list)` 就是空列表；若这里拒绝空集合，
    任何含列表字段的模型都无法完成校验（包括历史记录的反序列化）。
    """
    if value is None:
        raise ValueError("不能为空")
    if isinstance(value, str):
        parts = [part.strip() for part in re.split(r"[\n;；]+", value)]
        cleaned = [part for part in parts if part]
        if not cleaned:
            raise ValueError("字符串为空")
        return cleaned
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    raise ValueError(f"不支持的列表类型：{type(value).__name__}")


def _coerce_str_map(value: Any) -> dict[str, str]:
    """确保得到 dict[str, str]；嵌套值序列化为紧凑 JSON 而不是丢弃。

    同样允许空字典，理由见 `_coerce_string_list`。
    """
    if not isinstance(value, dict):
        raise ValueError(f"需要对象，得到 {type(value).__name__}")
    result: dict[str, str] = {}
    for key, item in value.items():
        if isinstance(item, str):
            result[str(key)] = item
        elif isinstance(item, (int, float, bool)):
            result[str(key)] = str(item)
        else:
            result[str(key)] = json.dumps(item, ensure_ascii=False)
    return result


#: 评分：接受 "84分" 这类写法并夹紧到 0–100
Score = Annotated[int, BeforeValidator(_coerce_score)]
#: 字符串列表：接受单个字符串或换行分隔文本
StringList = Annotated[list[str], BeforeValidator(_coerce_string_list)]
#: 字符串映射：值会被安全地字符串化
StrMap = Annotated[dict[str, str], BeforeValidator(_coerce_str_map)]


# ----------------------------------------------------------------------
# 逐字段校验
# ----------------------------------------------------------------------
@lru_cache(maxsize=512)
def _field_adapter(model_cls: type[BaseModel], field_name: str) -> TypeAdapter[Any]:
    """构造单字段的校验器。

    注意 `field.annotation` 会丢掉 Annotated 上的 BeforeValidator（那些元数据
    被 pydantic 挪到了 `field.metadata`），所以优先用 `rebuild_annotation()`
    把完整注解还原出来，否则 StringList / Score 这些宽容类型会失效。
    """
    field = model_cls.model_fields[field_name]
    rebuild = getattr(field, "rebuild_annotation", None)
    annotation = rebuild() if callable(rebuild) else field.annotation
    return TypeAdapter(annotation)


def coerce_partial(
    model_cls: type[TModel],
    data: Any,
    fallback: TModel,
    *,
    context: str = "",
) -> TModel:
    """把可能不完整的 dict 校验成模型，坏字段回退到 fallback 的对应值。

    :param model_cls: 目标模型类
    :param data: LLM 返回的原始 dict
    :param fallback: 逐字段兜底值
    :param context: 仅用于日志定位
    """
    if not isinstance(data, dict):
        return fallback

    values: dict[str, Any] = {}
    for name in model_cls.model_fields:
        if name not in data:
            values[name] = getattr(fallback, name)
            continue
        try:
            values[name] = _field_adapter(model_cls, name).validate_python(data[name])
        except (ValidationError, ValueError, TypeError):
            values[name] = getattr(fallback, name)

    try:
        return model_cls(**values)
    except ValidationError:
        # 逐字段都过了仍然失败，说明模型级校验器有额外约束（例如跨字段一致性），
        # 这时整块回退最安全。
        return fallback


__all__ = [
    "Score",
    "StrMap",
    "StringList",
    "coerce_partial",
    "extract_json_object",
]

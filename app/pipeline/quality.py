"""生成结果的无模型质量检查。

定位是「提醒」而不是「评分」：禁用词、标题超长、提示词为空这类可展示的内容
建议放这里；真正打分类的工作归 `pipeline/brand_review.py`（品牌一致性）与
`pipeline/vision_review.py`（图文评审）。
"""

from __future__ import annotations

from app.models.assets import PlatformAsset
from app.platforms.specs import resolve_platform

_EXAGGERATED_TERMS = ("全网第一", "绝对", "百分之百", "最强", "零风险", "永久")

#: 视觉提示词低于这个长度就认为「没写出东西」，出图会退化成通用素材。
#: 真实模型产出的提示词都在 100 字以上，所以这个阈值不会误报。
_MIN_PROMPT_CHARS = 12


def check_assets(
    assets: dict[str, PlatformAsset],
    *,
    forbidden_words: list[str] | None = None,
    include_title_warnings: bool = True,
) -> list[str]:
    warnings: list[str] = []
    forbidden = [word.strip() for word in (forbidden_words or []) if word.strip()]

    for platform, asset in assets.items():
        spec = resolve_platform(platform).spec
        if not asset.headline.strip() or not asset.copy_text.strip():
            warnings.append(f"平台「{platform}」素材信息不完整，缺少标题或正文。")

        # 只判「提示词是不是空的」，**不再**要求它包含产品名。
        #
        # 原先的判定是 `product_name not in asset.visual_prompt`，而视觉 Agent
        # 的系统提示词明确建议「image_prompt 建议使用英文，便于扩散模型理解」——
        # 真实模型照做之后，英文提示词里自然不会有中文产品名，于是**每次生成都
        # 误报**。演示模式一直没暴露，是因为兜底提示词恰好把产品名硬拼了进去。
        #
        # 「产出的图里到底有没有产品信息」现在由真正的图文一致性检查负责
        # （`pipeline/vision_review.py` 走 OCR 读像素），比字面匹配可靠得多。
        if len(asset.visual_prompt.strip()) < _MIN_PROMPT_CHARS:
            warnings.append(f"平台「{platform}」视觉提示词为空或过短，出图可能退化为通用素材。")

        if include_title_warnings and asset.headline and len(asset.headline) > spec.title_max_chars:
            warnings.append(
                f"平台「{platform}」标题超过建议上限："
                f"{len(asset.headline)}/{spec.title_max_chars} 字。"
            )
        text = " ".join((asset.headline, asset.copy_text, asset.cta))
        for word in forbidden:
            if word in text:
                warnings.append(f"平台「{platform}」素材检测到品牌禁用词「{word}」。")
        for term in _EXAGGERATED_TERMS:
            if term in text:
                warnings.append(f"平台「{platform}」素材含绝对化表述「{term}」，建议人工复核。")
    return _dedupe(warnings)


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


__all__ = ["check_assets"]

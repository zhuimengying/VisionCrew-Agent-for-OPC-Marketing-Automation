"""生成结果的无模型质量检查。"""

from __future__ import annotations

from app.models.assets import PlatformAsset
from app.platforms.specs import resolve_platform

_EXAGGERATED_TERMS = ("全网第一", "绝对", "百分之百", "最强", "零风险", "永久")


def check_assets(
    assets: dict[str, PlatformAsset],
    *,
    forbidden_words: list[str] | None = None,
    include_title_warnings: bool = True,
    product_name: str = "",
) -> list[str]:
    warnings: list[str] = []
    forbidden = [word.strip() for word in (forbidden_words or []) if word.strip()]

    for platform, asset in assets.items():
        spec = resolve_platform(platform).spec
        if not asset.headline.strip() or not asset.copy_text.strip():
            warnings.append(f"平台「{platform}」素材信息不完整，缺少标题或正文。")
        if product_name and product_name.casefold() not in asset.visual_prompt.casefold():
            warnings.append(f"平台「{platform}」视觉提示词未明确包含产品名称，建议检查图文一致性。")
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

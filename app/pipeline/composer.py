"""素材合成：把文案与视觉方案落到每个平台的具体产出上。

相比原实现（在 orchestrator 里 for 循环里 await）的三点改进：

1. **并发**：各平台互不依赖，用 `asyncio.gather` 一起发；原实现串行等待，
   三个平台就是三倍延迟。并发上限由 `MAX_CONCURRENT_IMAGES` 控制，
   避免把图像接口打限流。
2. **逐平台降级**：任何异常都被收敛成该平台的一条失败记录，
   不影响其他平台，也不会让整个请求失败。
3. **提示词优先级明确**：有优化后的提示词就用优化后的，否则用原始视觉提示词。
"""

from __future__ import annotations

import asyncio

from app.clients.base import ImageClient
from app.clients.image import render_placeholder_svg
from app.logging_setup import get_logger
from app.models.agents import CopyOutput, VisualOutput
from app.models.assets import ImageAsset, ImageRequest, PlatformAsset
from app.models.context import CampaignContext
from app.platforms.specs import ResolvedPlatform, normalize_platforms


class AssetComposer:
    def __init__(self, image_client: ImageClient, *, max_concurrent: int = 4) -> None:
        self._image = image_client
        # 信号量而不是无限制并发：图像接口通常有速率限制，
        # 平台数量增加时这里能兜住。
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent))
        self._logger = get_logger(__name__)

    async def compose(self, ctx: CampaignContext) -> dict[str, PlatformAsset]:
        copy = ctx.require_copy()
        visual = ctx.require_visual()
        prompt = self._resolve_prompt(ctx)
        platforms = normalize_platforms(ctx.request.platforms)
        if not platforms:
            return {}

        results = await asyncio.gather(
            *(self._build(item, copy, visual, prompt, ctx) for item in platforms),
            return_exceptions=True,
        )

        assets: dict[str, PlatformAsset] = {}
        for item, result in zip(platforms, results):
            if isinstance(result, BaseException):
                # _build 内部已经做了收敛，走到这里说明出了更意外的问题。
                # 第二层保险：仍然只影响这一个平台。
                self._logger.error("平台 %s 素材合成异常：%s", item.display_name, result)
                ctx.warn(f"{item.display_name} 素材合成异常，已降级为纯文本素材。")
                assets[item.display_name] = self._text_only_asset(item, copy, visual, prompt)
            else:
                assets[item.display_name] = result
        return assets

    # ------------------------------------------------------------------
    async def _build(
        self,
        item: ResolvedPlatform,
        copy: CopyOutput,
        visual: VisualOutput,
        prompt: str,
        ctx: CampaignContext,
    ) -> PlatformAsset:
        spec = item.spec
        try:
            async with self._semaphore:
                image = await self._image.generate(
                    ImageRequest(
                        prompt=prompt,
                        platform=item.display_name,
                        size=spec.size,
                        negative_prompt=visual.negative_prompt,
                    )
                )
        except Exception as exc:  # 图像客户端约定不抛异常，这里是第三层保险
            self._logger.error("平台 %s 图像生成调用异常：%s", item.display_name, exc)
            image = ImageAsset(
                status="failed",
                source="client",
                error=f"{type(exc).__name__}: {exc}",
                prompt=prompt,
                fallback_image_url=render_placeholder_svg(item.display_name, spec.size),
            )

        if image.status == "failed":
            ctx.warn(f"{item.display_name} 图像生成失败：{image.error}")

        return PlatformAsset(
            platform=item.display_name,
            size=spec.size,
            title_max_chars=spec.title_max_chars,
            headline=copy.headline,
            copy_text=self._resolve_platform_copy(copy, item),
            cta=copy.cta or "立即了解",
            visual_prompt=prompt,
            negative_prompt=visual.negative_prompt,
            layout=visual.layout,
            image=image,
        )

    def _text_only_asset(
        self,
        item: ResolvedPlatform,
        copy: CopyOutput,
        visual: VisualOutput,
        prompt: str,
    ) -> PlatformAsset:
        return PlatformAsset(
            platform=item.display_name,
            size=item.spec.size,
            title_max_chars=item.spec.title_max_chars,
            headline=copy.headline,
            copy_text=self._resolve_platform_copy(copy, item),
            cta=copy.cta or "立即了解",
            visual_prompt=prompt,
            negative_prompt=visual.negative_prompt,
            layout=visual.layout,
            image=ImageAsset(
                status="failed",
                source="composer",
                error="素材合成阶段出现异常",
                prompt=prompt,
                fallback_image_url=render_placeholder_svg(item.display_name, item.spec.size),
            ),
        )

    @staticmethod
    def _resolve_prompt(ctx: CampaignContext) -> str:
        """优先使用优化后的提示词；为空则回退到视觉 Agent 的原始提示词。"""
        if ctx.optimization is not None and ctx.optimization.optimized_prompt.strip():
            return ctx.optimization.optimized_prompt.strip()
        if ctx.visual is not None:
            return ctx.visual.image_prompt.strip()
        return ""

    @staticmethod
    def _resolve_platform_copy(copy: CopyOutput, item: ResolvedPlatform) -> str:
        """从 platform_copy 里取该平台文案。

        模型返回的键名未必与规整后的展示名一致（可能用英文别名、
        也可能带大小写差异），因此按「展示名 → 原始输入 → 平台别名」
        逐级宽松匹配，最后才回退到副标题。
        """
        mapping = copy.platform_copy or {}
        if mapping:
            lowered = {str(key).casefold(): value for key, value in mapping.items()}
            for candidate in (item.display_name, item.requested_name):
                found = lowered.get(candidate.casefold())
                if found:
                    return found
            for alias in (item.spec.key, *item.spec.aliases):
                found = lowered.get(alias.casefold())
                if found:
                    return found
        return copy.sub_headline


__all__ = ["AssetComposer"]

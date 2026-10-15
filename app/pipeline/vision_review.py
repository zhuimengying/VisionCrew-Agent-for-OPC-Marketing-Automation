"""图文评审：对合成后的成品图做文字可读性与图文一致性打分。

对应迭代计划 V0.3 收尾的两项。

**为什么放在 pipeline 而不是 agents。** `reviewer.py` 的旧注释建议
「新增一个 Agent 实现」，这里刻意不那样做：`BaseAgent` 的契约是
「拿 LLM 生成结构化输出」，而这两项评审根本不调用 LLM——它们读像素、
读 OCR 结果、按阈值判定。硬塞进去会得到一个不调 LLM 的 Agent，
既浪费它的降级/解析机制，也让「Agent 都要访问模型」这条心智失效。
放在 pipeline 下与 `AssetComposer` 平级，职责反而清楚：都是**确定性计算**。

**为什么在 composer 之后。** reviewer 跑在 composer 之前，评的是文本方案；
这里评的是最终图片。两者顺序不能颠倒，否则没有图可看。
"""

from __future__ import annotations

import asyncio
import re
import time
from difflib import SequenceMatcher

from app.clients.base import OCRClient
from app.logging_setup import get_logger
from app.models.assets import PlatformAsset
from app.models.context import CampaignContext
from app.models.vision import (
    ConsistencyReport,
    OCRRequest,
    OCRResult,
    PlatformVisionReview,
    ReadabilityReport,
    VisionReview,
)

#: 去掉空白、标点与符号，只留可比对的实义字符。
#: Python 的 \w 在 re.UNICODE 下包含中日韩文字，所以中文会被保留。
_NOISE_RE = re.compile(r"[\s\W_]+", re.UNICODE)

#: 一次评审最多往 warnings 里塞几条，避免刷屏
_WARNING_LIMIT = 4


def _normalize(text: object) -> str:
    """把文案压成可比对的形式：去标点空白、统一大小写。"""
    return _NOISE_RE.sub("", str(text or "")).casefold()


def _similarity(expected: str, actual: str) -> float:
    """expected 有多大比例出现在 actual 里（0-1）。

    先试整串包含——这是最常见的情况。不中时用最长公共子串占比给部分分，
    这样「标题太长在图里被截断」不会直接判 0，而是按截掉多少扣分，
    这比布尔式的「有/没有」更贴近真实观感。
    """
    if not expected:
        return 1.0
    if expected in actual:
        return 1.0
    matcher = SequenceMatcher(None, expected, actual, autojunk=False)
    longest = matcher.find_longest_match(0, len(expected), 0, len(actual)).size
    return longest / len(expected)


def expected_phrases(asset: PlatformAsset, product_name: str) -> list[tuple[str, str]]:
    """列出「理应在图里出现」的关键信息，返回 (标签, 原文)。

    只取三项真正该上图的：产品名、主标题、行动号召。
    卖点长文案通常不会完整上到图上，拿它算一致性只会制造假警报。
    """
    phrases: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, raw in (
        ("产品名", product_name),
        ("标题", asset.headline),
        ("行动号召", asset.cta),
    ):
        text = str(raw or "").strip()
        key = _normalize(text)
        if not key or key in seen:
            continue
        seen.add(key)
        phrases.append((label, text))
    return phrases


class VisionReviewer:
    """对成品图跑 OCR，产出可读性与一致性报告。"""

    def __init__(
        self,
        ocr: OCRClient,
        *,
        enabled: bool = True,
        min_font_ratio: float = 0.02,
        min_contrast: float = 3.0,
        match_threshold: float = 0.6,
        max_concurrent: int = 4,
    ) -> None:
        self._ocr = ocr
        self._enabled = enabled
        self._min_font_ratio = min_font_ratio
        self._min_contrast = min_contrast
        self._match_threshold = match_threshold
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent))
        self._logger = get_logger(__name__)

    async def review(
        self,
        ctx: CampaignContext,
        assets: dict[str, PlatformAsset],
    ) -> VisionReview:
        # OCR can inspect demo/fallback images too. The result is a text check of
        # the displayed image; the UI labels non-success images accordingly.
        reviewable = {
            name: asset
            for name, asset in assets.items()
            if _review_image_url(asset)
        }
        if not self._enabled or not reviewable:
            return VisionReview()

        if not self._ocr.available:
            review = self._unavailable(reviewable, "未安装或无法加载 OCR 后端（rapidocr）")
            ctx.warn("图文评审已跳过：未安装 OCR 后端 rapidocr。")
            return review

        names = list(reviewable)
        results = await asyncio.gather(
            *(self._review_one(ctx, reviewable[name]) for name in names),
            return_exceptions=True,
        )

        platforms: dict[str, PlatformVisionReview] = {}
        for name, result in zip(names, results):
            if isinstance(result, BaseException):
                # OCR 客户端约定不抛异常，这里是第二层保险
                self._logger.error("平台 %s 图文评审异常：%s", name, result)
                failed = PlatformVisionReview(
                    platform=name,
                    ocr="failed",
                    ocr_backend=self._ocr.backend,
                    ocr_error=f"{type(result).__name__}: {result}",
                )
                # 顺手写回资产，免得汇总里说「失败」而卡片的 vision 却是 null
                assets[name].vision = failed
                platforms[name] = failed
            else:
                platforms[name] = result

        review = self._aggregate(platforms)
        self._emit_warnings(ctx, review)
        return review

    # ------------------------------------------------------------------
    async def _review_one(
        self,
        ctx: CampaignContext,
        asset: PlatformAsset,
    ) -> PlatformVisionReview:
        started = time.perf_counter()
        image_url = _review_image_url(asset)
        if not image_url:
            asset.vision = PlatformVisionReview(
                platform=asset.platform,
                ocr="unavailable",
                ocr_backend=self._ocr.backend,
                ocr_error="该平台没有可评审的图片",
            )
            return asset.vision

        async with self._semaphore:
            result = await self._ocr.extract(
                OCRRequest(image_url=image_url, platform=asset.platform, size=asset.size)
            )

        texts = result.texts
        readability = self._readability(result)
        consistency = self._consistency(asset, ctx, texts)

        scored = [
            report.score
            for report in (readability, consistency)
            if report.available
        ]
        score = round(sum(scored) / len(scored)) if scored else 0
        asset.vision = PlatformVisionReview(
            platform=asset.platform,
            ocr=result.status,
            ocr_backend=result.backend or self._ocr.backend,
            ocr_error=result.error,
            texts=texts,
            readability=readability,
            consistency=consistency,
            score=score,
            elapsed_ms=_elapsed_ms(started),
        )
        return asset.vision

    def _readability(self, result: OCRResult) -> ReadabilityReport:
        """按阈值判定文字是否看得清。"""
        if result.status != "ok":
            return ReadabilityReport(available=False)

        regions = result.regions
        if not regions:
            # 识别成功但一个字都没有——对营销图来说这本身就是问题
            return ReadabilityReport(
                available=True,
                region_count=0,
                score=0,
                issues=["图中未识别到任何文字"],
            )

        ratios = [item.height_ratio for item in regions if item.height_ratio > 0]
        contrasts = [item.contrast_ratio for item in regions if item.contrast_ratio is not None]
        min_ratio = min(ratios) if ratios else 0.0
        min_contrast = min(contrasts) if contrasts else None
        has_edge = any(item.near_edge for item in regions)

        issues: list[str] = []
        score = 100
        if min_ratio and min_ratio < self._min_font_ratio:
            score -= 30
            issues.append(
                f"最小字号仅占画面高度 {min_ratio:.1%}，低于建议的 {self._min_font_ratio:.0%}"
            )
        if min_contrast is not None and min_contrast < self._min_contrast:
            score -= 30
            issues.append(
                f"最低文字对比度 {min_contrast:.1f}:1，低于建议的 {self._min_contrast:.1f}:1"
            )
        if has_edge:
            score -= 20
            issues.append("有文字贴到画面边缘，存在被裁切的风险")

        return ReadabilityReport(
            available=True,
            region_count=len(regions),
            min_height_ratio=round(min_ratio, 4),
            min_contrast_ratio=round(min_contrast, 2) if min_contrast is not None else None,
            has_edge_risk=has_edge,
            score=max(0, min(100, score)),
            issues=issues,
        )

    def _consistency(
        self,
        asset: PlatformAsset,
        ctx: CampaignContext,
        texts: list[str],
    ) -> ConsistencyReport:
        """核对文案里的关键信息是否真的上到了图上。"""
        phrases = expected_phrases(asset, ctx.request.product_name)
        if not phrases:
            return ConsistencyReport(available=False)

        joined = _normalize("".join(texts))
        matched: list[str] = []
        missing: list[str] = []
        ratios: list[float] = []
        for label, raw in phrases:
            ratio = _similarity(_normalize(raw), joined)
            ratios.append(ratio)
            (matched if ratio >= self._match_threshold else missing).append(f"{label}「{raw}」")

        coverage = sum(ratios) / len(ratios)
        issues: list[str] = []
        if missing:
            issues.append("图中未完整出现：" + "、".join(missing))

        return ConsistencyReport(
            available=True,
            score=max(0, min(100, round(coverage * 100))),
            matched=matched,
            missing=missing,
            coverage=round(coverage, 4),
            issues=issues,
        )

    def _aggregate(self, platforms: dict[str, PlatformVisionReview]) -> VisionReview:
        values = list(platforms.values())
        readability = [item.readability.score for item in values if item.readability.available]
        consistency = [item.consistency.score for item in values if item.consistency.available]
        # 总分只统计识别成功的平台，避免「识别失败=0 分」把均值拉垮
        successful = [item.score for item in values if item.ocr == "ok"]

        issues: list[str] = []
        for item in values:
            for issue in (*item.readability.issues, *item.consistency.issues):
                issues.append(f"[{item.platform}] {issue}")

        return VisionReview(
            platforms=platforms,
            overall_score=round(sum(successful) / len(successful)) if successful else 0,
            readability_score=round(sum(readability) / len(readability)) if readability else 0,
            consistency_score=round(sum(consistency) / len(consistency)) if consistency else 0,
            ocr_available=any(item.ocr == "ok" for item in values),
            ocr_backend=next((item.ocr_backend for item in values if item.ocr_backend), ""),
            issues=issues,
        )

    def _unavailable(
        self,
        assets: dict[str, PlatformAsset],
        reason: str,
    ) -> VisionReview:
        platforms = {
            name: PlatformVisionReview(
                platform=name,
                ocr="unavailable",
                ocr_backend=self._ocr.backend,
                ocr_error=reason,
            )
            for name in assets
        }
        for name, value in platforms.items():
            assets[name].vision = value
        return VisionReview(
            platforms=platforms,
            ocr_available=False,
            ocr_backend=self._ocr.backend,
            issues=[reason],
        )

    def _emit_warnings(self, ctx: CampaignContext, review: VisionReview) -> None:
        """把问题同步进 warnings。

        这一版前端不展示新的图文评审区块，而 warnings 是前端**已经有**的
        展示位置。把真问题放进去，不必等前端改版就能看到评审结论。
        """
        emitted = 0
        for value in review.platforms.values():
            for issue in (*value.readability.issues, *value.consistency.issues):
                if emitted >= _WARNING_LIMIT:
                    return
                ctx.warn(f"{value.platform} 图文评审：{issue}")
                emitted += 1


def _review_image_url(asset: PlatformAsset) -> str:
    """挑出用于评审的图片地址。

    生成失败时仍然评占位图——那是使用者实际会看到的东西，
    评它比直接说「没有图」更有用。
    """
    return asset.image.image_url or asset.image.fallback_image_url or ""


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


__all__ = ["VisionReviewer", "expected_phrases"]

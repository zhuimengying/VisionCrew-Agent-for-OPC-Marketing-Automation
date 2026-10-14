"""品牌一致性评分：核对产出有没有守住品牌档案的约束。

对应迭代计划 V0.4 的最后一项「生成品牌一致性评分」。

与 `VisionReviewer` 同类：**不调用 LLM**，全是确定性规则，所以放在 pipeline
下与 Composer 平级，而不是做成 Agent（理由见 `vision_review.py` 的说明）。

**只评客观可验证的三项：**

1. **禁用词遵守** —— 硬约束，出现即按平台扣分；
2. **偏好词使用** —— 软偏好，按覆盖率给分；
3. **品牌色落实** —— 去像素里查，而不是信提示词。

品牌档案里的 `visual_style` / `logo_instruction` 会被喂进提示词影响生成，
但没法从产出里验证是否被遵守，因此**不参与打分**。与其编一个分数，
不如如实不评 —— 这与 `vision` 里「没评就别给 0 分」是同一条原则。

第 3 项是这里唯一需要读像素的检查。它存在的意义很具体：品牌色只是写进了
提示词，**不代表图里真的用上了**；真实图像接口完全可能忽略它。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import numpy as np

from app.clients.image import parse_hex_color
from app.clients.image_source import decode_raster, load_image_bytes
from app.logging_setup import get_logger
from app.models.assets import PlatformAsset
from app.models.brand import BrandCheck, BrandConsistency
from app.models.campaign import BrandProfile
from app.models.context import CampaignContext

#: 命中品牌色的判定阈值：RGB 欧氏距离。太松会把接近的杂色算成品牌色，
#: 太紧则抗锯齿边缘与轻微色偏都会被漏掉。
_COLOR_DISTANCE = 48
#: 命中面积下限。低于这个像素占比不算「用上了品牌色」，用来压掉误判。
_COLOR_MIN_RATIO = 0.005
#: 抽样步长。品牌色是「成片出现」的，隔点抽样不影响判断，
#: 却能把 150 万像素降到约 10 万，省掉一次可观的 CPU。
_SAMPLE_STEP = 4
#: 一个平台命中禁用词扣多少分
_FORBIDDEN_PENALTY = 40
#: 最多往 warnings 里塞几条，避免刷屏
_WARNING_LIMIT = 4


def asset_review_text(asset: PlatformAsset) -> str:
    """素材里参与品牌校对的文本。

    只取真正对外的文案，不含 `visual_prompt` —— 提示词里出现品牌词是
    **我们自己的输入**，拿它算「品牌一致性」等于自己给自己打分。
    """
    return " ".join((asset.headline, asset.copy_text, asset.cta))


def color_presence_ratio(
    image: np.ndarray,
    target: tuple[int, int, int],
    *,
    distance: int = _COLOR_DISTANCE,
    step: int = _SAMPLE_STEP,
) -> float:
    """图中与目标色足够接近的像素占比（0-1）。"""
    sampled = image[::step, ::step]
    if sampled.size == 0:
        return 0.0
    difference = sampled.astype(np.int32) - np.array(target, dtype=np.int32)
    # 比**平方**距离，省一次开方；用欧氏距离而不是逐通道阈值，
    # 后者会把「灰一点的同色」也算命中。
    distance_sq = (difference**2).sum(axis=2)
    return float((distance_sq <= distance * distance).mean())


def _measure_presence(
    data: bytes,
    target: tuple[int, int, int],
    *,
    distance: int,
    step: int,
) -> float | None:
    """解码图片并算品牌色占比；解码不了返回 None（该平台不参与）。"""
    image = decode_raster(data)
    return color_presence_ratio(image, target, distance=distance, step=step)


class BrandReviewer:
    """按品牌档案核对一致性并打分。"""

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        images_dir: Path,
        enabled: bool = True,
        color_distance: int = _COLOR_DISTANCE,
        color_min_ratio: float = _COLOR_MIN_RATIO,
    ) -> None:
        self._http = http
        self._images_dir = images_dir
        self._enabled = enabled
        self._color_distance = color_distance
        self._color_min_ratio = color_min_ratio
        self._logger = get_logger(__name__)

    async def review(
        self,
        ctx: CampaignContext,
        assets: dict[str, PlatformAsset],
    ) -> BrandConsistency:
        if not self._enabled or not assets:
            return BrandConsistency()

        profile = ctx.request.brand_profile
        checks = [
            self._check_forbidden(assets, profile),
            self._check_preferred(assets, profile),
            await self._check_brand_color(assets, profile),
        ]

        scored = [item for item in checks if item.available]
        if not scored:
            # 档案里没有任何可验证的约束 —— 如实报「未评」，而不是给 100 分
            return BrandConsistency(checks=checks)

        review = BrandConsistency(
            available=True,
            score=round(sum(item.score for item in scored) / len(scored)),
            checks=checks,
            issues=[
                f"{item.label}：{issue}" for item in scored for issue in item.issues
            ],
        )
        self._emit_warnings(ctx, review)
        return review

    # ------------------------------------------------------------------
    def _check_forbidden(
        self,
        assets: dict[str, PlatformAsset],
        profile: BrandProfile,
    ) -> BrandCheck:
        words = [word.strip() for word in profile.forbidden_words if word.strip()]
        if not words:
            return BrandCheck(
                key="forbidden_words",
                label="禁用词遵守",
                available=False,
                detail="品牌档案未声明禁用词",
            )

        hits: list[tuple[str, list[str]]] = []
        for platform, asset in assets.items():
            text = asset_review_text(asset)
            found = [word for word in words if word in text]
            if found:
                hits.append((platform, found))

        if not hits:
            return BrandCheck(
                key="forbidden_words",
                label="禁用词遵守",
                available=True,
                score=100,
                detail="未出现禁用词",
            )

        return BrandCheck(
            key="forbidden_words",
            label="禁用词遵守",
            available=True,
            score=max(0, 100 - _FORBIDDEN_PENALTY * len(hits)),
            detail=f"{len(hits)} 个平台命中禁用词",
            issues=[
                f"平台「{platform}」出现品牌禁用词：{'、'.join(found)}"
                for platform, found in hits
            ],
        )

    def _check_preferred(
        self,
        assets: dict[str, PlatformAsset],
        profile: BrandProfile,
    ) -> BrandCheck:
        words = [word.strip() for word in profile.preferred_words if word.strip()]
        if not words:
            return BrandCheck(
                key="preferred_words",
                label="偏好词使用",
                available=False,
                detail="品牌档案未声明偏好词",
            )

        # 偏好词是**品牌层面**的诉求（希望整套素材反复强化这几个词），
        # 所以按整套素材的覆盖率算，而不是逐平台要求每个词都出现。
        joined = " ".join(asset_review_text(asset) for asset in assets.values())
        missing = [word for word in words if word not in joined]
        used_count = len(words) - len(missing)

        return BrandCheck(
            key="preferred_words",
            label="偏好词使用",
            available=True,
            score=round(used_count / len(words) * 100),
            detail=f"用上 {used_count}/{len(words)} 个偏好词",
            issues=[f"未使用品牌偏好词：{'、'.join(missing)}"] if missing else [],
        )

    async def _check_brand_color(
        self,
        assets: dict[str, PlatformAsset],
        profile: BrandProfile,
    ) -> BrandCheck:
        colors = [
            parsed
            for parsed in (parse_hex_color(raw) for raw in profile.colors)
            if parsed is not None
        ]
        if not colors:
            return BrandCheck(
                key="brand_color",
                label="品牌色落实",
                available=False,
                detail="品牌档案未声明合法的品牌色",
            )

        target = colors[0]
        used: list[str] = []
        unused: list[str] = []
        for platform, asset in assets.items():
            ratio = await self._measure(asset, target)
            if ratio is None:
                continue
            (used if ratio >= self._color_min_ratio else unused).append(platform)

        checked = len(used) + len(unused)
        if checked == 0:
            return BrandCheck(
                key="brand_color",
                label="品牌色落实",
                available=False,
                detail="没有可读取的图片，未评",
            )

        return BrandCheck(
            key="brand_color",
            label="品牌色落实",
            available=True,
            score=round(len(used) / checked * 100),
            detail=f"{len(used)}/{checked} 个平台的图里检出了品牌色",
            issues=(
                [f"平台「{'、'.join(unused)}」的图里未检出品牌色（可能被图像服务忽略）"]
                if unused
                else []
            ),
        )

    async def _measure(
        self,
        asset: PlatformAsset,
        target: tuple[int, int, int],
    ) -> float | None:
        """读图并返回品牌色像素占比；读不到或不是位图时返回 None。"""
        url = asset.image.image_url or asset.image.fallback_image_url or ""
        if not url:
            return None
        try:
            data = await load_image_bytes(
                url, images_dir=self._images_dir, http=self._http
            )
            # 解码 + 逐像素统计是 CPU 工作，放到线程里，别阻塞事件循环
            return await asyncio.to_thread(
                _measure_presence,
                data,
                target,
                distance=self._color_distance,
                step=_SAMPLE_STEP,
            )
        except Exception as exc:  # noqa: BLE001 - 单个平台读不到就跳过，不该影响整次评审
            self._logger.debug("品牌色校验跳过 %s：%s", asset.platform, exc)
            return None

    def _emit_warnings(self, ctx: CampaignContext, review: BrandConsistency) -> None:
        """把品牌问题同步进 warnings。

        与图文评审同样的理由：本版前端不展示新评分区块，而 warnings 是
        前端**已经有**的展示位置，不必等前端改版就能看到结论。

        **跳过禁用词那一项**：它已经由 `pipeline/quality.py` 作为内容质量提醒
        报过一次了。这里再报一遍，使用者会看到两条措辞不同、说的却是同一件事
        的警告。分工是：提醒归 quality.py，评分归这里，各管一头。
        """
        emitted = 0
        for check in review.checks:
            if check.key == "forbidden_words":
                continue
            for issue in check.issues:
                if emitted >= _WARNING_LIMIT:
                    return
                ctx.warn(f"品牌一致性：{issue}")
                emitted += 1


__all__ = ["BrandReviewer", "asset_review_text", "color_presence_ratio"]

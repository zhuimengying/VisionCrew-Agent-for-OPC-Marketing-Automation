"""文字识别客户端实现。

两个后端，由 `clients.factory.build_ocr_client` 选择：

- `RapidOCRClient` —— 真实 OCR。用 rapidocr（PP-OCRv6，onnxruntime 推理），
  模型随 Python 包分发，**装完即可离线运行**，不需要密钥。
- `NullOCRClient` —— 没有可用后端时的占位实现。它明确回报「不可用」，
  而不是假装识别过。这样「无密钥也能跑通完整流程」这条产品特性不受影响。

与 `ImageClient` 同一约定：`extract()` **不抛异常**，失败编码进 `OCRResult`。

两个工程细节：
1. **引擎懒加载**。RapidOCR() 的构造很轻，但首次推理要装载三个 ONNX 模型。
   放在进程启动时会让 /api/health 变慢，所以推迟到第一次真正识别。
2. **推理走线程池**。OCR 是同步且 CPU 密集的，直接在事件循环里调用会
   阻塞住整个服务（包括其他请求的流式响应）。

图片读取与解码在 `clients/image_source.py`，与品牌色校验共用一份 ——
那里的路径处理是安全敏感的，不该有两份实现。
"""

from __future__ import annotations

import asyncio
import importlib.util
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from app.clients.image_source import (
    UnsupportedImage,
    decode_raster,
    load_image_bytes,
)
from app.logging_setup import get_logger
from app.models.vision import OCRRequest, OCRResult, TextRegion

logger = get_logger(__name__)

#: 贴边判定的边距比例：文字块落在图片边缘这个比例以内就算有裁切风险
_EDGE_MARGIN_RATIO = 0.015
#: 对比度计算时取的分位数，避免被抗锯齿的过渡像素带偏
_DARK_PERCENTILE = 10.0
_LIGHT_PERCENTILE = 90.0


class _EngineUnavailable(Exception):
    """OCR 引擎不可用（未安装或导入失败）。"""


class _EngineUnavailable(Exception):
    """OCR 引擎不可用（未安装或导入失败）。"""


# ----------------------------------------------------------------------
# 像素工具
# ----------------------------------------------------------------------
def _srgb_to_linear(channel: np.ndarray) -> np.ndarray:
    """sRGB 分量转线性光强，WCAG 对比度的前置步骤。"""
    return np.where(
        channel <= 0.04045,
        channel / 12.92,
        ((channel + 0.055) / 1.055) ** 2.4,
    )


def relative_luminance(rgb: np.ndarray) -> np.ndarray:
    """按 WCAG 定义计算相对亮度。

    :param rgb: 形状 (..., 3)、取值 0-255 的 sRGB 数组
    :return: 形状 (...) 的相对亮度
    """
    normalized = np.asarray(rgb, dtype=np.float64) / 255.0
    linear = _srgb_to_linear(normalized)
    return 0.2126 * linear[..., 0] + 0.7152 * linear[..., 1] + 0.0722 * linear[..., 2]


def contrast_ratio(rgb: np.ndarray) -> float | None:
    """估算一块区域里「文字色 vs 背景色」的对比度。

    直接取整块区域的最亮/最暗像素会被抗锯齿边缘和噪点带偏，所以取
    亮暗两侧的分位数当作前景色与背景色。这不是精确的字体着色，
    但对「这段字在背景上清不清楚」这个判断足够稳定。

    :return: WCAG 对比度（1-21）；区域为空或纯色时返回 None
    """
    if rgb.size == 0:
        return None
    luminance = relative_luminance(rgb).ravel()
    if luminance.size == 0:
        return None
    dark = float(np.percentile(luminance, _DARK_PERCENTILE))
    light = float(np.percentile(luminance, _LIGHT_PERCENTILE))
    if light - dark < 1e-6:
        # 整块几乎同色：要么没有文字，要么文字与背景同色
        return 1.0
    return (light + 0.05) / (dark + 0.05)


def _box_bounds(box: Any) -> tuple[float, float, float, float] | None:
    """把 OCR 返回的四边形压成 (x0, y0, x1, y1)。"""
    try:
        points = np.asarray(box, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if points.ndim != 2 or points.shape[0] < 3 or points.shape[1] < 2:
        return None
    xs = points[:, 0]
    ys = points[:, 1]
    return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())


def _as_list(value: Any) -> list[Any]:
    """把 rapidocr 的返回值转成 list。

    不能写成 `value or []`：`.boxes` / `.scores` 是 numpy 数组，
    对多元素数组做真值判断会抛 "truth value of an array is ambiguous"。
    """
    if value is None:
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _to_regions(result: Any, image: np.ndarray) -> list[TextRegion]:
    """把 rapidocr 的输出转成与后端无关的 `TextRegion` 列表。"""
    texts = [str(item) for item in _as_list(getattr(result, "txts", None))]
    boxes = _as_list(getattr(result, "boxes", None))
    scores = _as_list(getattr(result, "scores", None))

    height, width = image.shape[0], image.shape[1]
    edge_x = width * _EDGE_MARGIN_RATIO
    edge_y = height * _EDGE_MARGIN_RATIO

    regions: list[TextRegion] = []
    for index, text in enumerate(texts):
        if not text.strip():
            continue
        confidence = 0.0
        if index < len(scores):
            try:
                confidence = float(scores[index])
            except (TypeError, ValueError):
                confidence = 0.0

        region = TextRegion(text=text, confidence=confidence)
        bounds = _box_bounds(boxes[index]) if index < len(boxes) else None
        if bounds is not None:
            x0, y0, x1, y1 = bounds
            region.height = max(0.0, y1 - y0)
            region.height_ratio = region.height / height if height else 0.0
            region.near_edge = bool(
                x0 <= edge_x or y0 <= edge_y or x1 >= width - edge_x or y1 >= height - edge_y
            )
            left = max(0, int(np.floor(x0)))
            top = max(0, int(np.floor(y0)))
            right = min(width, int(np.ceil(x1)))
            bottom = min(height, int(np.ceil(y1)))
            if right > left and bottom > top:
                region.contrast_ratio = contrast_ratio(image[top:bottom, left:right])
        regions.append(region)
    return regions


# ----------------------------------------------------------------------
# 真实后端
# ----------------------------------------------------------------------
class RapidOCRClient:
    """基于 rapidocr 的离线文字识别。"""

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        images_dir: Path,
        min_confidence: float = 0.5,
    ) -> None:
        self._http = http
        self._images_dir = images_dir
        self._min_confidence = min_confidence
        self._engine: Any = None
        self._import_error: str | None = None
        # 用线程锁而不是 asyncio 锁：引擎是在工作线程里构造的
        self._engine_lock = threading.Lock()

    # ---- 协议实现 ----
    @property
    def backend(self) -> str:
        return "rapidocr"

    @property
    def available(self) -> bool:
        if self._engine is not None:
            return True
        if self._import_error is not None:
            return False
        # find_spec 不触发真正的导入，避免只为探测就付出装载代价
        try:
            return importlib.util.find_spec("rapidocr") is not None
        except (ImportError, ValueError):
            return False

    async def extract(self, request: OCRRequest) -> OCRResult:
        started = time.perf_counter()
        try:
            data = await load_image_bytes(
                request.image_url,
                images_dir=self._images_dir,
                http=self._http,
            )
        except UnsupportedImage as exc:
            return self._failure("unavailable", str(exc), started)
        except Exception as exc:  # noqa: BLE001 - 读取失败一律降级，不冒泡
            logger.warning("读取图片失败（%s）：%s", request.platform, exc)
            return self._failure("failed", f"读取图片失败：{exc}", started)

        try:
            regions = await asyncio.to_thread(self._recognize, data)
        except _EngineUnavailable as exc:
            return self._failure("unavailable", str(exc), started)
        except Exception as exc:  # noqa: BLE001 - 识别失败同样不该让生成失败
            logger.warning("文字识别失败（%s）：%s", request.platform, exc)
            return self._failure("failed", f"文字识别失败：{exc}", started)

        return OCRResult(
            status="ok",
            backend=self.backend,
            regions=regions,
            elapsed_ms=_elapsed_ms(started),
        )

    async def aclose(self) -> None:
        # 引擎本身没有需要显式释放的资源；共享的连接池由容器持有
        return None

    # ---- 内部 ----
    def _failure(self, status: str, error: str, started: float) -> OCRResult:
        return OCRResult(
            status=status,  # type: ignore[arg-type]
            backend=self.backend,
            error=error,
            elapsed_ms=_elapsed_ms(started),
        )

    def _ensure_engine(self) -> Any:
        with self._engine_lock:
            if self._engine is not None:
                return self._engine
            if self._import_error is not None:
                raise _EngineUnavailable(self._import_error)
            try:
                from rapidocr import RapidOCR  # type: ignore[import-not-found]
            except Exception as exc:  # noqa: BLE001 - 缺依赖/版本不符都归为不可用
                self._import_error = f"导入 rapidocr 失败：{type(exc).__name__}: {exc}"
                raise _EngineUnavailable(self._import_error) from exc
            try:
                self._engine = RapidOCR()
                # **必须放在构造之后**：RapidOCR() 内部会重建 logger 并把级别设回
                # INFO，先降噪会被它覆盖掉。实测顺序：
                #   import 后=20(INFO) → 降噪后=30(WARNING) → 构造后=20(INFO)
                # 于是首次推理装载模型时又会刷一屏 INFO。
                _quiet_rapidocr_logs()
            except Exception as exc:  # noqa: BLE001
                self._import_error = f"初始化 rapidocr 失败：{type(exc).__name__}: {exc}"
                raise _EngineUnavailable(self._import_error) from exc
            logger.info("OCR 引擎就绪：%s", self.backend)
            return self._engine

    def _recognize(self, data: bytes) -> list[TextRegion]:
        """在工作线程里执行识别（同步、CPU 密集）。"""
        engine = self._ensure_engine()
        image = decode_raster(data)
        result = engine(image)
        regions = _to_regions(result, image)
        return [item for item in regions if item.confidence >= self._min_confidence]


def _quiet_rapidocr_logs() -> None:
    """rapidocr 默认把每个模型的装载都打到 INFO，演示时非常吵。

    **调用时机有约束**：必须在 `RapidOCR()` 构造之后调用。构造函数内部会重建
    这个 logger 并把级别设回 INFO，放在构造之前会被直接覆盖掉
    （实测：import 后 20 → 降噪后 30 → 构造后又是 20）。
    """
    try:
        import logging

        logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    except Exception:  # noqa: BLE001 - 日志降噪失败不值得影响识别
        pass


class NullOCRClient:
    """没有可用 OCR 后端时的占位实现。"""

    def __init__(self, reason: str = "") -> None:
        self._reason = reason

    @property
    def backend(self) -> str:
        return "none"

    @property
    def available(self) -> bool:
        return False

    async def extract(self, request: OCRRequest) -> OCRResult:
        return OCRResult(
            status="unavailable",
            backend=self.backend,
            error=self._reason or "未配置 OCR 后端",
            elapsed_ms=0,
        )

    async def aclose(self) -> None:
        return None


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


__all__ = [
    "NullOCRClient",
    "RapidOCRClient",
    "contrast_ratio",
    "relative_luminance",
]

"""OCR 客户端的单元测试。

重点覆盖三类东西：

1. **像素工具**：WCAG 对比度的算法本身（黑白应为 21:1）。
2. **输出转换**：把 rapidocr 的返回值转成 `TextRegion`。这里有一条
   真实 bug 的回归——`.boxes` / `.scores` 是 numpy 数组，
   对它们做真值判断会抛 "truth value of an array is ambiguous"。
3. **降级路径**：读不到图、格式不支持、后端没装时，都必须如实回报，
   而不是抛异常或假装成功。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import httpx
import numpy as np
import pytest

from app.clients.image_source import (
    UnsupportedImage,
    decode_data_uri,
    decode_raster,
)
from app.clients.ocr import (
    NullOCRClient,
    RapidOCRClient,
    _to_regions,
    contrast_ratio,
    relative_luminance,
)
from app.models.vision import OCRRequest

_RAPIDOCR_INSTALLED = importlib.util.find_spec("rapidocr") is not None


class _FakeResult:
    """模仿 rapidocr 的返回对象：字段都是 numpy 数组。"""

    def __init__(self, txts: object, boxes: object, scores: object) -> None:
        self.txts = txts
        self.boxes = boxes
        self.scores = scores


# ----------------------------------------------------------------------
# 像素工具
# ----------------------------------------------------------------------
class TestRelativeLuminance:
    def test_black_and_white_endpoints(self) -> None:
        assert relative_luminance(np.array([[[0, 0, 0]]], dtype=np.uint8))[0, 0] == pytest.approx(0.0)
        assert relative_luminance(np.array([[[255, 255, 255]]], dtype=np.uint8))[0, 0] == pytest.approx(1.0)

    def test_green_is_brighter_than_red_and_blue(self) -> None:
        """按 WCAG 的系数，人眼对绿最敏感。"""
        red = relative_luminance(np.array([[[255, 0, 0]]], dtype=np.uint8))[0, 0]
        green = relative_luminance(np.array([[[0, 255, 0]]], dtype=np.uint8))[0, 0]
        blue = relative_luminance(np.array([[[0, 0, 255]]], dtype=np.uint8))[0, 0]
        assert blue < red < green


class TestContrastRatio:
    def test_black_on_white_is_21(self) -> None:
        """纯黑配纯白是 WCAG 对比度的上限 21:1。"""
        patch = np.full((20, 20, 3), 255, dtype=np.uint8)
        patch[5:15, :] = 0
        assert contrast_ratio(patch) == pytest.approx(21.0, abs=0.1)

    def test_uniform_region_returns_one(self) -> None:
        """整块同色说明这里没有可辨认的文字，退化为 1:1。"""
        assert contrast_ratio(np.full((10, 10, 3), 128, dtype=np.uint8)) == 1.0

    def test_empty_region_returns_none(self) -> None:
        assert contrast_ratio(np.zeros((0, 0, 3), dtype=np.uint8)) is None

    def test_invisible_text_scores_lower_than_dark_text(self) -> None:
        """浅灰字配白底，对比度必须明显低于黑字配白底——这是可读性判定的基础。"""
        background = np.full((20, 20, 3), 255, dtype=np.uint8)

        dark = background.copy()
        dark[5:15, :] = 40

        faint = background.copy()
        faint[5:15, :] = 235

        assert contrast_ratio(faint) < 3.0 < contrast_ratio(dark)


# ----------------------------------------------------------------------
# rapdoc 输出 -> TextRegion
# ----------------------------------------------------------------------
class TestToRegions:
    def _image(self, height: int = 1000, width: int = 800) -> np.ndarray:
        return np.full((height, width, 3), 255, dtype=np.uint8)

    def test_converts_numpy_arrays(self) -> None:
        """回归：`.boxes` / `.scores` 是 ndarray。

        原实现写成 `getattr(result, "boxes", None) or []`，
        对多元素数组做真值判断会抛 ValueError，导致识别全部失败。
        """
        result = _FakeResult(
            txts=np.array(["标题", "立即购买"]),
            boxes=np.array(
                [
                    [[10, 200], [210, 200], [210, 260], [10, 260]],
                    [[10, 900], [110, 900], [110, 950], [10, 950]],
                ]
            ),
            scores=np.array([0.98, 0.91]),
        )
        regions = _to_regions(result, self._image())

        assert [item.text for item in regions] == ["标题", "立即购买"]
        assert regions[0].confidence == pytest.approx(0.98)
        assert regions[1].confidence == pytest.approx(0.91)

    def test_computes_height_ratio(self) -> None:
        """字号用「占画面高度的比例」表示，这样跨尺寸可比。"""
        result = _FakeResult(
            txts=np.array(["标题"]),
            boxes=np.array([[[10, 200], [210, 200], [210, 260], [10, 260]]]),
            scores=np.array([0.9]),
        )
        region = _to_regions(result, self._image(height=1000))[0]

        assert region.height == pytest.approx(60.0)
        assert region.height_ratio == pytest.approx(0.06)

    def test_flags_text_near_the_edge(self) -> None:
        """贴边文字有被裁切的风险，必须被标出来。"""
        result = _FakeResult(
            txts=np.array(["贴边的", "安全的"]),
            boxes=np.array(
                [
                    # x 从 2 开始，落在 1.5% 的边距（800*0.015=12）之内
                    [[2, 400], [200, 400], [200, 460], [2, 460]],
                    [[100, 400], [300, 400], [300, 460], [100, 460]],
                ]
            ),
            scores=np.array([0.9, 0.9]),
        )
        regions = _to_regions(result, self._image())

        assert regions[0].near_edge is True
        assert regions[1].near_edge is False

    def test_measures_contrast_from_pixels(self) -> None:
        """对比度要真的去读图，而不是给个固定值。"""
        image = self._image(height=1000, width=800)
        image[480:500, 100:300] = 0  # 框内画一块深色笔画

        result = _FakeResult(
            txts=np.array(["标题"]),
            boxes=np.array([[[100, 470], [300, 470], [300, 510], [100, 510]]]),
            scores=np.array([0.9]),
        )
        region = _to_regions(result, image)[0]

        assert region.contrast_ratio is not None
        assert region.contrast_ratio > 10

    def test_survives_missing_boxes(self) -> None:
        """有的后端不返回坐标；此时仍要给出文字，只是判不了字号。"""
        result = _FakeResult(txts=["标题"], boxes=None, scores=None)
        regions = _to_regions(result, self._image())

        assert [item.text for item in regions] == ["标题"]
        assert regions[0].height_ratio == 0.0
        assert regions[0].contrast_ratio is None

    def test_skips_blank_text(self) -> None:
        result = _FakeResult(txts=["  ", "标题"], boxes=None, scores=None)
        assert [item.text for item in _to_regions(result, self._image())] == ["标题"]

    def test_mismatched_lengths_do_not_crash(self) -> None:
        """文字比坐标多时不能越界。"""
        result = _FakeResult(
            txts=np.array(["甲", "乙", "丙"]),
            boxes=np.array([[[0, 0], [10, 0], [10, 10], [0, 10]]]),
            scores=np.array([0.9]),
        )
        regions = _to_regions(result, self._image())

        assert len(regions) == 3
        assert regions[0].confidence == pytest.approx(0.9)
        assert regions[2].confidence == 0.0


# ----------------------------------------------------------------------
# 图片解码
# ----------------------------------------------------------------------
class TestDecodeDataUri:
    def test_decodes_base64_png(self) -> None:
        # 1x1 透明 PNG
        payload = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/"
            "q842iQAAAABJRU5ErkJggg=="
        )
        data = decode_data_uri(f"data:image/png;base64,{payload}")
        assert data.startswith(b"\x89PNG")

    def test_rejects_svg_explicitly(self) -> None:
        """SVG 不是位图。要明确拒绝，而不是把标记文本当像素去读。"""
        with pytest.raises(UnsupportedImage, match="SVG"):
            decode_data_uri("data:image/svg+xml,%3Csvg%3E%3C/svg%3E")

    def test_rejects_empty_payload(self) -> None:
        with pytest.raises(UnsupportedImage):
            decode_data_uri("data:image/png;base64,")

    def test_rejects_broken_base64(self) -> None:
        with pytest.raises(UnsupportedImage):
            decode_data_uri("data:image/png;base64,!!!不是 base64!!!")


class TestDecodeRaster:
    def test_garbage_is_rejected(self) -> None:
        with pytest.raises(UnsupportedImage):
            decode_raster(b"this is definitely not an image")

    def test_png_round_trips_to_rgb_array(self) -> None:
        from app.clients.image import render_placeholder_png

        url = render_placeholder_png("小红书", "320x240")
        import base64

        array = decode_raster(base64.b64decode(url.split(",", 1)[1]))
        assert array.shape == (240, 320, 3)


# ----------------------------------------------------------------------
# 客户端行为
# ----------------------------------------------------------------------
@pytest.fixture
async def ocr_client(tmp_path: Path):
    http = httpx.AsyncClient()
    client = RapidOCRClient(http=http, images_dir=tmp_path, min_confidence=0.5)
    try:
        yield client
    finally:
        await client.aclose()
        await http.aclose()


class TestRapidOCRClientDegradation:
    def test_backend_name(self) -> None:
        http = httpx.AsyncClient()
        client = RapidOCRClient(http=http, images_dir=Path("."))
        assert client.backend == "rapidocr"

    async def test_svg_image_reports_unavailable(self, ocr_client: RapidOCRClient) -> None:
        """SVG 读不了，要报「不可用」而不是「识别失败」。"""
        result = await ocr_client.extract(
            OCRRequest(image_url="data:image/svg+xml,%3Csvg%3E%3C/svg%3E", platform="小红书")
        )
        assert result.status == "unavailable"
        assert result.backend == "rapidocr"
        assert "SVG" in (result.error or "")

    async def test_empty_url_reports_unavailable(self, ocr_client: RapidOCRClient) -> None:
        result = await ocr_client.extract(OCRRequest(image_url="", platform="小红书"))
        assert result.status == "unavailable"

    async def test_missing_local_file_reports_failed(self, ocr_client: RapidOCRClient) -> None:
        """文件读不到属于「这次失败」，不是「后端做不了」，两者要分开。"""
        result = await ocr_client.extract(
            OCRRequest(image_url="/generated/不存在的图.png", platform="小红书")
        )
        assert result.status == "failed"
        assert "不存在" in (result.error or "")

    async def test_never_raises_on_bad_input(self, ocr_client: RapidOCRClient) -> None:
        """对外契约是不抛异常：任何输入都要收敛成结果对象。"""
        for bad in ("", "data:image/png;base64,!!!!", "ftp://example.com/a.png", "\x00"):
            result = await ocr_client.extract(OCRRequest(image_url=bad, platform="x"))
            assert result.status in {"unavailable", "failed"}


class TestNullOCRClient:
    async def test_reports_unavailable_with_reason(self) -> None:
        client = NullOCRClient("没装 rapidocr")
        assert client.available is False
        assert client.backend == "none"

        result = await client.extract(OCRRequest(image_url="whatever", platform="小红书"))
        assert result.status == "unavailable"
        assert result.error == "没装 rapidocr"
        assert result.regions == []

    async def test_has_default_reason(self) -> None:
        result = await NullOCRClient().extract(OCRRequest(image_url="whatever"))
        assert result.error


# ----------------------------------------------------------------------
# 真实识别（装了 rapidocr 才跑）
# ----------------------------------------------------------------------
@pytest.mark.skipif(not _RAPIDOCR_INSTALLED, reason="未安装 rapidocr")
class TestRapidOCRRealRecognition:
    async def test_reads_chinese_text_from_a_rendered_image(
        self,
        ocr_client: RapidOCRClient,
    ) -> None:
        """端到端：渲染一张带中文的图，交给真实引擎识别。

        这是「OCR 真的能用」的最终凭据——前面所有用例都只是替身与工具函数。
        """
        from app.clients.image import render_placeholder_png

        url = render_placeholder_png(
            "小红书",
            "1024x1024",
            headline="限时五折",
            sub_headline="好产品自己会说话",
            cta="立即购买",
            product_name="轻量便携咖啡杯",
        )
        result = await ocr_client.extract(OCRRequest(image_url=url, platform="小红书"))

        assert result.status == "ok", result.error
        assert result.regions, "没有识别到任何文字"

        joined = "".join(result.texts)
        for expected in ("轻量便携咖啡杯", "限时五折", "立即购买"):
            assert expected in joined, f"没认出 {expected!r}；实际识别到：{result.texts}"

    async def test_regions_carry_readability_facts(self, ocr_client: RapidOCRClient) -> None:
        """识别结果必须带出判读可读性所需的事实，否则评审无从下手。"""
        from app.clients.image import render_placeholder_png

        url = render_placeholder_png("小红书", "1024x1024", headline="限时五折", cta="立即购买")
        result = await ocr_client.extract(OCRRequest(image_url=url, platform="小红书"))

        assert result.status == "ok"
        for region in result.regions:
            assert region.confidence > 0
            assert region.height_ratio > 0
            assert region.contrast_ratio is not None

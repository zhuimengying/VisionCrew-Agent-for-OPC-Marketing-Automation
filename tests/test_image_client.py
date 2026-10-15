"""真实图像接口客户端（`openai_compatible`）的测试。

这个客户端此前**完全没有测试**，而它接连暴露过两个真实问题：

1. 服务商返回的是**带签名的临时 URL**（智谱 CogView 实测 6 天过期），
   原实现直接透传，链接一过期记录里的图就集体失效；
2. 只落盘不叠字，产出的是一张**没有文案的纯背景照** ——
   图文一致性必然判 0 分，而且那本来也不是可投放的营销素材。

所以这里锁住：远程图落盘、**文案确实叠上去**、失败时优雅回退。
"""

from __future__ import annotations

import io
from typing import Any

import httpx
import pytest
from PIL import Image, ImageDraw

from app.clients.image import (
    OpenAICompatibleImageClient,
    _fit_background,
    render_placeholder_png_bytes,
)
from app.models.assets import ImageRequest


def make_image(width: int, height: int, fmt: str = "PNG", color=(200, 120, 80)) -> bytes:
    """造一张**真能解码**的图。

    用「魔数 + 零字节」拼假图是不行的：`Image.open` 解不开会抛异常，
    叠字逻辑被跳过，测试就变成在验证回退分支 —— 看着全绿，其实没测到东西。
    """
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format=fmt)
    return buffer.getvalue()


def make_client(
    images_dir,
    generation_body: dict[str, Any],
    *,
    image_bytes: bytes | None = None,
    image_status: int = 200,
    seen: list[str] | None = None,
) -> tuple[OpenAICompatibleImageClient, httpx.AsyncClient]:
    payload = image_bytes if image_bytes is not None else make_image(1024, 1536, "JPEG")

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        if request.url.path.endswith("/images/generations"):
            return httpx.Response(200, json=generation_body)
        return httpx.Response(image_status, content=payload)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = OpenAICompatibleImageClient(
        http=http,
        base_url="https://api.example.test/v1",
        api_key="test-key",
        model="test-model",
        images_dir=images_dir,
    )
    return client, http


def request(**overrides: Any) -> ImageRequest:
    data: dict[str, Any] = {
        "prompt": "一只咖啡杯",
        "size": "1024x1536",
        "platform": "小红书",
        "headline": "轻便随行，保温在线",
        "sub_headline": "230 克，单手可握",
        "cta": "去逛逛",
        "product_name": "轻量便携咖啡杯",
        "brand_colors": ["#b04a1c"],
    }
    data.update(overrides)
    return ImageRequest(**data)


class TestFitBackground:
    """底图必须「覆盖并居中裁剪」，不能拉伸。"""

    def test_output_matches_target_size(self) -> None:
        out = _fit_background(make_image(300, 200), 1024, 1536)
        assert out.size == (1024, 1536)

    def test_square_target_keeps_aspect_by_center_cropping(self) -> None:
        # 左半红、右半蓝 → 裁中心后两种颜色都应保留；若是拉伸，颜色分布会不同
        source = Image.new("RGB", (200, 100), (255, 0, 0))
        ImageDraw.Draw(source).rectangle((100, 0, 199, 99), fill=(0, 0, 255))
        buffer = io.BytesIO()
        source.save(buffer, format="PNG")

        out = _fit_background(buffer.getvalue(), 100, 100)
        assert out.size == (100, 100)
        left = out.getpixel((10, 50))
        right = out.getpixel((89, 50))
        assert left[0] > left[2], f"左侧应偏红，实得 {left}"
        assert right[2] > right[0], f"右侧应偏蓝，实得 {right}"

    def test_tall_target_from_wide_source(self) -> None:
        out = _fit_background(make_image(2048, 512), 1024, 1536)
        assert out.size == (1024, 1536)


class TestTextIsComposited:
    """核心：真实接口返回的底图必须被叠上文案。"""

    async def test_output_is_png_of_requested_size(self, tmp_path) -> None:
        client, http = make_client(
            tmp_path,
            {"data": [{"url": "https://cdn.example.test/a_watermark.png"}]},
            image_bytes=make_image(2048, 2048, "JPEG"),
        )
        asset = await client.generate(request(size="1024x1536"))
        await http.aclose()

        assert asset.status == "success", asset.error
        saved = tmp_path / asset.image_url.split("/")[-1]
        with Image.open(saved) as composed:
            assert composed.size == (1024, 1536)

    async def test_composition_changes_the_pixels(self, tmp_path) -> None:
        """叠字之后画面必须与原始底图不同 —— 否则等于没叠。"""
        background = make_image(1024, 1536, "JPEG", color=(255, 255, 255))
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/a.png"}]},
            image_bytes=background,
        )
        asset = await client.generate(request())
        await http.aclose()

        saved = tmp_path / asset.image_url.split("/")[-1]
        with Image.open(saved) as composed:
            # 纯白底图上叠了深色底衬，必然出现明显暗像素
            darkest = min(composed.convert("L").getdata())
            assert darkest < 120, f"没有检测到叠字/底衬痕迹（最暗像素 {darkest}）"

    async def test_prompt_text_reaches_the_renderer(self, tmp_path) -> None:
        """直接比对：叠字结果应与用同一底图手工渲染的一致。"""
        background = make_image(1024, 1536, "JPEG")
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/a.png"}]},
            image_bytes=background,
        )
        req = request()
        asset = await client.generate(req)
        await http.aclose()

        expected = render_placeholder_png_bytes(
            req.platform, req.size, headline=req.headline, sub_headline=req.sub_headline,
            cta=req.cta, product_name=req.product_name, brand_colors=req.brand_colors,
            background=background,
        )
        saved = (tmp_path / asset.image_url.split("/")[-1]).read_bytes()
        assert saved == expected

    async def test_base64_path_is_also_composited(self, tmp_path) -> None:
        import base64

        encoded = base64.b64encode(make_image(1024, 1536, "PNG")).decode()
        client, http = make_client(tmp_path, {"data": [{"b64_json": encoded}]})
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success", asset.error
        assert asset.image_url.endswith(".png")
        with Image.open(tmp_path / asset.image_url.split("/")[-1]) as composed:
            assert composed.size == (1024, 1536)


class TestGracefulFallback:
    """任何一环失败都不能让整张图失败。"""

    async def test_download_failure_falls_back_to_remote_url(self, tmp_path) -> None:
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/x.png"}]}, image_status=403
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success", asset.error
        assert asset.image_url == "https://cdn.example.test/x.png"

    async def test_empty_download_falls_back_to_remote_url(self, tmp_path) -> None:
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/x.png"}]}, image_bytes=b""
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success", asset.error
        assert asset.image_url == "https://cdn.example.test/x.png"

    async def test_connection_error_falls_back(self, tmp_path) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            if req.url.path.endswith("/images/generations"):
                return httpx.Response(200, json={"data": [{"url": "https://cdn.example.test/x.png"}]})
            raise httpx.ConnectError("boom", request=req)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = OpenAICompatibleImageClient(
            http=http, base_url="https://api.example.test/v1", api_key="k",
            model="m", images_dir=tmp_path,
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success", asset.error
        assert asset.image_url == "https://cdn.example.test/x.png"

    async def test_undecodable_background_keeps_raw_image(self, tmp_path) -> None:
        """底图解不开时不能连图一起丢：原样落盘，后缀按魔数定。"""
        jpeg_like = b"\xff\xd8\xff\xe0" + b"\x00" * 64
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/x_watermark.png"}]},
            image_bytes=jpeg_like,
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success", asset.error
        assert asset.image_url.endswith(".jpg"), asset.image_url
        assert (tmp_path / asset.image_url.split("/")[-1]).read_bytes() == jpeg_like


class TestContract:
    """接口约定：`generate()` 不抛异常，失败编码进 `status`。"""

    async def test_neither_url_nor_b64_marks_failed(self, tmp_path) -> None:
        client, http = make_client(tmp_path, {"data": [{}]})
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "failed"
        assert asset.error
        assert asset.fallback_image_url, "失败时仍应给出占位图"

    async def test_empty_data_array_marks_failed(self, tmp_path) -> None:
        client, http = make_client(tmp_path, {"data": []})
        asset = await client.generate(request())
        await http.aclose()
        assert asset.status == "failed"

    async def test_bad_json_marks_failed(self, tmp_path) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            if req.url.path.endswith("/images/generations"):
                return httpx.Response(200, text="<html>not json</html>")
            return httpx.Response(200, content=make_image(64, 64))

        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = OpenAICompatibleImageClient(
            http=http, base_url="https://api.example.test/v1", api_key="k",
            model="m", images_dir=tmp_path,
        )
        asset = await client.generate(request())
        await http.aclose()
        assert asset.status == "failed"

    async def test_download_url_is_actually_requested(self, tmp_path) -> None:
        seen: list[str] = []
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/a.png"}]}, seen=seen
        )
        await client.generate(request())
        await http.aclose()

        assert any("cdn.example.test" in url for url in seen)
        assert any(url.endswith("/images/generations") for url in seen)


class TestPlaceholderStillWorks:
    """不传 background 时行为不变（演示/降级路径）。"""

    def test_solid_background_still_renders(self) -> None:
        payload = render_placeholder_png_bytes("小红书", "1024x1536", headline="标题")
        with Image.open(io.BytesIO(payload)) as image:
            assert image.size == (1024, 1536)

    def test_platform_tag_moved_to_top_right(self) -> None:
        """右下角要留给服务商水印，标签挪到右上。

        用纯白底图判断，否则照片本身的暗部会污染断言。
        文案块是**垂直居中**的（不是贴底），所以底部留白区应当仍是白的。
        """
        payload = render_placeholder_png_bytes(
            "小红书", "1024x1536", headline="标题",
            background=make_image(1024, 1536, "PNG", color=(255, 255, 255)),
        )
        with Image.open(io.BytesIO(payload)) as image:
            grey = image.convert("L")
            top_right = min(grey.crop((700, 20, 1010, 140)).getdata())
            bottom_right = min(grey.crop((700, 1400, 1024, 1520)).getdata())
            middle = min(grey.crop((0, 600, 1024, 940)).getdata())

        assert top_right < 100, "右上角应有平台标签（含深色底衬）"
        assert middle < 120, "文案区应有深色底衬"
        assert bottom_right > 200, "右下角应保持空白，不被标签占用"

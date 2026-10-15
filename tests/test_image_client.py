"""真实图像接口客户端（`openai_compatible`）的测试。

这个客户端此前**完全没有测试**，而它刚暴露过一个真实问题：服务商返回的是
**带签名的临时 URL**（智谱 CogView 实测 6 天过期），原实现直接透传，
于是链接一过期记录里的图片就集体失效、图文评审也取不到图。

所以这里锁住两件事：远程图必须落盘、失败时必须优雅回退。
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.clients.image import OpenAICompatibleImageClient
from app.models.assets import ImageRequest

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP_BYTES = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 64


def make_client(
    images_dir,
    generation_body: dict[str, Any],
    *,
    image_bytes: bytes = JPEG_BYTES,
    image_status: int = 200,
    seen: list[str] | None = None,
) -> tuple[OpenAICompatibleImageClient, httpx.AsyncClient]:
    """构造客户端，用 MockTransport 同时伪造成生成接口与图片下载。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        if request.url.path.endswith("/images/generations"):
            return httpx.Response(200, json=generation_body)
        return httpx.Response(image_status, content=image_bytes)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = OpenAICompatibleImageClient(
        http=http,
        base_url="https://api.example.test/v1",
        api_key="test-key",
        model="test-model",
        images_dir=images_dir,
    )
    return client, http


def request() -> ImageRequest:
    return ImageRequest(prompt="一只咖啡杯", size="1024x1536", platform="小红书")


class TestRemoteUrlIsPersisted:
    """服务商给 URL 时，必须下载到本地，不能把临时地址存进记录。"""

    async def test_url_is_replaced_by_local_path(self, tmp_path) -> None:
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/x_watermark.png"}]}
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success"
        assert asset.image_url.startswith("/generated/"), asset.image_url
        assert "cdn.example.test" not in asset.image_url, "远程地址不应进入记录"

        saved = tmp_path / asset.image_url.split("/")[-1]
        assert saved.exists()
        assert saved.read_bytes() == JPEG_BYTES

    async def test_extension_comes_from_content_not_url(self, tmp_path) -> None:
        """服务商 URL 写 `.png`、内容却是 JPEG —— 后缀必须按魔数定。"""
        client, http = make_client(
            tmp_path, {"data": [{"url": "https://cdn.example.test/x_watermark.png"}]}
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.image_url.endswith(".jpg"), asset.image_url

    @pytest.mark.parametrize(
        ("data", "suffix"),
        [(PNG_BYTES, ".png"), (JPEG_BYTES, ".jpg"), (WEBP_BYTES, ".webp")],
    )
    async def test_each_format_gets_its_own_suffix(self, tmp_path, data, suffix) -> None:
        client, http = make_client(
            tmp_path,
            {"data": [{"url": "https://cdn.example.test/x.png"}]},
            image_bytes=data,
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.image_url.endswith(suffix), asset.image_url

    async def test_download_is_actually_requested(self, tmp_path) -> None:
        seen: list[str] = []
        client, http = make_client(
            tmp_path,
            {"data": [{"url": "https://cdn.example.test/x.png"}]},
            seen=seen,
        )
        await client.generate(request())
        await http.aclose()

        assert any("cdn.example.test" in url for url in seen)
        assert any(url.endswith("/images/generations") for url in seen)


class TestGracefulFallback:
    """下载失败不能让整张图失败 —— 图片至少在链接有效期内还能显示。"""

    async def test_download_failure_falls_back_to_remote_url(self, tmp_path) -> None:
        client, http = make_client(
            tmp_path,
            {"data": [{"url": "https://cdn.example.test/x.png"}]},
            image_status=403,
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success", asset.error
        assert asset.image_url == "https://cdn.example.test/x.png"

    async def test_empty_download_falls_back_to_remote_url(self, tmp_path) -> None:
        client, http = make_client(
            tmp_path,
            {"data": [{"url": "https://cdn.example.test/x.png"}]},
            image_bytes=b"",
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


class TestBase64Path:
    """`b64_json` 分支本来就落盘，别被这次改动弄坏。"""

    async def test_b64_json_is_persisted(self, tmp_path) -> None:
        import base64

        encoded = base64.b64encode(PNG_BYTES).decode()
        client, http = make_client(tmp_path, {"data": [{"b64_json": encoded}]})
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success"
        assert asset.image_url.startswith("/generated/")
        assert asset.image_url.endswith(".png")

    async def test_data_uri_prefix_is_stripped(self, tmp_path) -> None:
        import base64

        encoded = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
        client, http = make_client(tmp_path, {"data": [{"b64_json": encoded}]})
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "success"
        assert asset.image_url.endswith(".png")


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
            return httpx.Response(200, content=JPEG_BYTES)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = OpenAICompatibleImageClient(
            http=http, base_url="https://api.example.test/v1", api_key="k",
            model="m", images_dir=tmp_path,
        )
        asset = await client.generate(request())
        await http.aclose()

        assert asset.status == "failed"

"""共享图片读取模块的测试。

单独测它而不是只靠 OCR 的用例间接覆盖，有两个原因：

1. 它现在是**共享**模块（OCR 与品牌色校验都用），契约要显式钉住；
2. 里面最要紧的一段是**路径穿越防护** —— 文件名来自 URL，
   而这项以前只有间接覆盖。
"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

import httpx
import pytest

from app.clients.image_source import (
    UnsupportedImage,
    decode_data_uri,
    decode_raster,
    load_image_bytes,
)


def png_bytes(color: tuple[int, int, int] = (10, 20, 30), size: tuple[int, int] = (4, 4)) -> bytes:
    """现场生成一张合法 PNG。

    刻意不硬编码 base64：手抄的字符串很难保证没被截断，而只校验魔数的
    测试发现不了 —— 真的去解码时才会炸。
    """
    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def png_data_uri(color: tuple[int, int, int] = (10, 20, 30)) -> str:
    return "data:image/png;base64," + base64.b64encode(png_bytes(color)).decode("ascii")


def make_png(path: Path, color: tuple[int, int, int] = (10, 20, 30)) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color).save(path)
    return path


@pytest.fixture
async def http():
    client = httpx.AsyncClient()
    try:
        yield client
    finally:
        await client.aclose()


class TestDecodeDataUri:
    def test_base64_png(self) -> None:
        data = decode_data_uri(png_data_uri())
        assert data.startswith(b"\x89PNG")
        assert decode_raster(data).shape == (4, 4, 3)

    def test_url_encoded_payload(self) -> None:
        """非 base64 的 data URI 也要能读（历史记录里出现过这种形式）。"""
        assert decode_data_uri("data:text/plain,hello%20world") == b"hello world"

    def test_svg_is_rejected(self) -> None:
        """SVG 不是位图。要明确拒绝，而不是把标记文本当像素读。"""
        with pytest.raises(UnsupportedImage, match="SVG"):
            decode_data_uri("data:image/svg+xml,%3Csvg%3E%3C/svg%3E")

    def test_empty_payload(self) -> None:
        with pytest.raises(UnsupportedImage):
            decode_data_uri("data:image/png;base64,")

    def test_broken_base64(self) -> None:
        with pytest.raises(UnsupportedImage):
            decode_data_uri("data:image/png;base64,!!!不是 base64!!!")


class TestDecodeRaster:
    def test_returns_rgb_array(self) -> None:
        import numpy as np

        array = decode_raster(png_bytes(color=(1, 2, 3), size=(3, 5)))

        assert array.shape == (5, 3, 3)  # (高, 宽, 通道)
        assert array.dtype == np.uint8
        assert tuple(array[0, 0]) == (1, 2, 3)

    def test_garbage_is_rejected(self) -> None:
        with pytest.raises(UnsupportedImage):
            decode_raster(b"this is definitely not an image")


class TestLoadImageBytes:
    async def test_data_uri(self, tmp_path: Path, http: httpx.AsyncClient) -> None:
        data = await load_image_bytes(png_data_uri(), images_dir=tmp_path, http=http)
        assert data.startswith(b"\x89PNG")

    async def test_local_generated_file(
        self, tmp_path: Path, http: httpx.AsyncClient
    ) -> None:
        make_png(tmp_path / "abc.png")

        data = await load_image_bytes("/generated/abc.png", images_dir=tmp_path, http=http)

        assert data.startswith(b"\x89PNG")

    async def test_missing_local_file_is_not_unsupported(
        self, tmp_path: Path, http: httpx.AsyncClient
    ) -> None:
        """「读不到」与「做不了」要分开：文件缺失抛 FileNotFoundError。

        调用方据此记成 failed 而不是 unavailable —— 前者是这次没读到，
        后者是这张图根本做不了分析。
        """
        with pytest.raises(FileNotFoundError):
            await load_image_bytes("/generated/nope.png", images_dir=tmp_path, http=http)

    @pytest.mark.parametrize(
        "hostile",
        [
            "../secret.png",
            "../../secret.png",
            "/generated/../../secret.png",
            "..\\secret.png",
            "subdir/../../../secret.png",
        ],
    )
    async def test_path_traversal_cannot_escape(
        self, tmp_path: Path, http: httpx.AsyncClient, hostile: str
    ) -> None:
        """回归：文件名来自 URL，直接拼路径会读到项目外的任意文件。

        目录外放一个同名文件，确保「读不到」而不是「读到了别的文件」。
        """
        make_png(tmp_path / "secret.png", color=(255, 0, 0))
        images_dir = tmp_path / "images"
        images_dir.mkdir()

        with pytest.raises(FileNotFoundError):
            await load_image_bytes(hostile, images_dir=images_dir, http=http)

    async def test_empty_url_is_unsupported(
        self, tmp_path: Path, http: httpx.AsyncClient
    ) -> None:
        with pytest.raises(UnsupportedImage):
            await load_image_bytes("   ", images_dir=tmp_path, http=http)

    async def test_remote_url_is_fetched(self, tmp_path: Path) -> None:
        """http(s) 分支：远端图片应被原样取回。"""
        payload = png_bytes()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=payload)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            data = await load_image_bytes(
                "https://example.com/a.png", images_dir=tmp_path, http=client
            )

        assert data == payload

    async def test_remote_failure_propagates(self, tmp_path: Path) -> None:
        """远端 4xx/5xx 属于「这次没读到」，不该被伪装成 UnsupportedImage。"""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(httpx.HTTPStatusError):
                await load_image_bytes(
                    "https://example.com/a.png", images_dir=tmp_path, http=client
                )

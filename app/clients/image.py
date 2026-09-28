"""图像客户端实现。

两个关键约定（都写在 `clients.base.ImageClient` 的文档里）：

1. `generate()` **不抛异常**，失败编码进 `ImageAsset.status`，
   这样多平台并发生成时单个平台失败不会拖垮整批；
2. 失败时依然给出 `fallback_image_url` 占位图，但**不写进 `image_url`**，
   避免把「失败」伪装成「成功」——原实现把降级结果塞进 `fallback` 嵌套字段，
   前端很难判断到底成没成。
"""

from __future__ import annotations

import base64
import binascii
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4
from xml.sax.saxutils import escape as xml_escape

import httpx

from app.clients.http_retry import post_with_retry
from app.errors import ImageGenerationError, VisionCrewError
from app.logging_setup import get_logger
from app.models.assets import ImageAsset, ImageRequest

logger = get_logger(__name__)

_SIZE_RE = re.compile(r"^\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*$")
_DEFAULT_SIZE = (1024, 1024)


def parse_size(size: str) -> tuple[int, int]:
    """解析 "1024x1536"。无法识别时回退到 1024x1024 而不是崩溃。"""
    matched = _SIZE_RE.match(size or "")
    if not matched:
        return _DEFAULT_SIZE
    width, height = int(matched.group(1)), int(matched.group(2))
    if width <= 0 or height <= 0:
        return _DEFAULT_SIZE
    return width, height


def render_placeholder_svg(platform: str, size: str) -> str:
    """生成演示/降级用的内联 SVG（data URI）。

    两个修正：
    - viewBox 跟随真实尺寸。原实现固定 `viewBox="0 0 1024 1024"`，
      而 width/height 是 1024x1536，导致竖版占位图被拉伸变形；
    - 平台名做 XML 转义。它来自用户输入，直接拼进 SVG 会破坏文档结构。
    """
    width, height = parse_size(size)
    scale = min(width, height)
    inset = int(scale * 0.078)
    box = scale - inset * 2
    title_size = max(12, int(scale * 0.062))
    subtitle_size = max(10, int(scale * 0.030))

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="{width}" height="{height}" fill="#eef6f1"/>'
        f'<rect x="{inset}" y="{inset}" width="{box}" height="{box}" rx="24" fill="#dceee2"/>'
        f'<text x="{width // 2}" y="{height // 2 - title_size // 3}" text-anchor="middle" '
        f'font-size="{title_size}" font-family="Arial, Helvetica, sans-serif" '
        f'fill="#276749">{xml_escape(platform)}</text>'
        f'<text x="{width // 2}" y="{height // 2 + subtitle_size}" text-anchor="middle" '
        f'font-size="{subtitle_size}" font-family="Arial, Helvetica, sans-serif" '
        f'fill="#466052">Demo visual preview</text>'
        f"</svg>"
    )
    return f"data:image/svg+xml,{quote(svg)}"


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _sniff_extension(data: bytes) -> str:
    """按魔数判断图片格式。

    原实现把 base64 结果一律写成 `.png`，遇到 JPEG/WebP 会得到后缀与内容
    不符的文件，部分浏览器据此判断 MIME 时会出问题。
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:3] == b"GIF":
        return ".gif"
    return ".png"


class DemoImageClient:
    """不调用外部接口，返回内置 SVG 占位图。"""

    def __init__(self, reason: str = "") -> None:
        self.reason = reason

    async def generate(self, request: ImageRequest) -> ImageAsset:
        return ImageAsset(
            status="demo",
            image_url=render_placeholder_svg(request.platform, request.size),
            source="demo",
            prompt=request.prompt,
            elapsed_ms=0,
        )

    async def aclose(self) -> None:
        return None


class OpenAICompatibleImageClient:
    """调用 OpenAI 兼容的 /images/generations 接口。"""

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        model: str,
        images_dir: Path,
        timeout_seconds: float = 120.0,
        max_retries: int = 1,
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._images_dir = images_dir
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    async def generate(self, request: ImageRequest) -> ImageAsset:
        started = time.perf_counter()
        payload: dict[str, Any] = {
            "model": self._model,
            "prompt": request.prompt,
            "size": request.size,
            "n": 1,
        }
        # 刻意不发送 negative_prompt：OpenAI 兼容实现对未知字段的容忍度不一致，
        # 有的直接返回 400。负向提示词目前只作为提示词文本的一部分使用。

        try:
            response = await post_with_retry(
                self._http,
                f"{self._base_url}/images/generations",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                payload=payload,
                timeout=self._timeout,
                max_retries=self._max_retries,
                error_cls=ImageGenerationError,
                label=f"图像接口[{request.platform}]",
            )
            try:
                body = response.json()
            except ValueError as exc:
                raise ImageGenerationError(f"图像接口响应不是合法 JSON：{exc}") from exc

            image_url = self._resolve_image_url(self._first_item(body))
            return ImageAsset(
                status="success",
                image_url=image_url,
                source="api",
                prompt=request.prompt,
                elapsed_ms=_elapsed_ms(started),
            )
        except VisionCrewError as exc:
            logger.warning("平台 %s 图像生成失败，已降级为占位图：%s", request.platform, exc)
            return self._failure(request, str(exc), started)
        except Exception as exc:  # pragma: no cover - 兜底，防止未知错误炸掉整批
            logger.exception("平台 %s 图像生成出现未预期错误", request.platform)
            return self._failure(request, f"未预期错误：{exc!r}", started)

    # ------------------------------------------------------------------
    def _failure(self, request: ImageRequest, error: str, started: float) -> ImageAsset:
        return ImageAsset(
            status="failed",
            source="api",
            error=error,
            prompt=request.prompt,
            elapsed_ms=_elapsed_ms(started),
            fallback_image_url=render_placeholder_svg(request.platform, request.size),
        )

    @staticmethod
    def _first_item(body: Any) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ImageGenerationError("图像接口响应不是 JSON 对象")
        data = body.get("data")
        if not isinstance(data, list) or not data:
            raise ImageGenerationError("图像接口响应缺少非空的 data 数组")
        first = data[0]
        if not isinstance(first, dict):
            raise ImageGenerationError("图像接口响应的 data[0] 不是对象")
        return first

    def _resolve_image_url(self, item: dict[str, Any]) -> str:
        url = item.get("url")
        if isinstance(url, str) and url.strip():
            return url.strip()

        encoded = item.get("b64_json")
        if isinstance(encoded, str) and encoded.strip():
            path = self._persist_base64(encoded)
            return f"/generated/{path.name}"

        raise ImageGenerationError("图像接口既未返回 url 也未返回 b64_json")

    def _persist_base64(self, encoded: str) -> Path:
        # 有些实现会带上 data URI 前缀，这里统一剥掉
        raw = encoded.split(",", 1)[-1] if encoded.startswith("data:") else encoded
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ImageGenerationError(f"图像 base64 解码失败：{exc}") from exc
        if not data:
            raise ImageGenerationError("图像 base64 内容为空")

        self._images_dir.mkdir(parents=True, exist_ok=True)
        path = self._images_dir / f"{uuid4().hex}{_sniff_extension(data)}"
        try:
            path.write_bytes(data)
        except OSError as exc:
            raise ImageGenerationError(f"图像写入磁盘失败：{exc}") from exc
        return path

    async def aclose(self) -> None:
        return None


__all__ = [
    "DemoImageClient",
    "OpenAICompatibleImageClient",
    "parse_size",
    "render_placeholder_svg",
]

"""图片读取与解码：把各种形式的图片地址统一成像素。

两个消费者：

- `clients/ocr.py` —— 文字识别前要先拿到像素；
- `pipeline/brand_review.py` —— 核对生成图里到底有没有出现品牌色。

第二个消费者出现时才抽出来的。真正促使这么做的是这里的路径处理是
**安全敏感**的：文件名来自 URL，直接拼路径会形成目录穿越
（`../../` 可读到项目外任意文件）。两处各写一份，迟早会有一处漏掉防护。
"""

from __future__ import annotations

import base64
import binascii
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote_to_bytes

import httpx
import numpy as np

from app.errors import VisionCrewError


class UnsupportedImage(VisionCrewError):
    """这张图做不了像素级分析（地址为空、是 SVG、解码失败）。

    刻意与「读不到」区分开：文件缺失、网络错误属于「这次没读到」，
    抛普通异常由调用方记成失败；这个异常表示「这个能力对这张图不适用」，
    调用方应当记成「不可用」而不是「失败」。
    """


def decode_data_uri(value: str) -> bytes:
    """解析 data URI。只接受位图，SVG 明确拒绝而不是把标记当像素读。"""
    header, _, payload = value.partition(",")
    if not payload:
        raise UnsupportedImage("data URI 内容为空")
    lowered = header.lower()
    if "svg" in lowered:
        raise UnsupportedImage("SVG 不是位图，无法做像素级分析")

    if "base64" in lowered:
        try:
            return base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise UnsupportedImage(f"data URI base64 解码失败：{exc}") from exc
    return unquote_to_bytes(payload)


async def load_image_bytes(
    image_url: str,
    *,
    images_dir: Path,
    http: httpx.AsyncClient,
) -> bytes:
    """把各种形式的图片地址统一读成字节。

    支持三种形式：data URI、`/generated/<文件名>`、`http(s)` URL。

    :raises UnsupportedImage: 地址不可解析或不是位图
    :raises FileNotFoundError: 本地文件不存在（属于「这次没读到」）
    """
    value = (image_url or "").strip()
    if not value:
        raise UnsupportedImage("图片地址为空")

    if value.startswith("data:"):
        return decode_data_uri(value)

    if value.startswith(("http://", "https://")):
        response = await http.get(value, timeout=30.0)
        response.raise_for_status()
        return response.content

    # 本地生成图：**只取文件名**，防止路径穿越
    name = Path(value).name
    if not name:
        raise UnsupportedImage(f"无法识别的图片地址：{value[:80]}")
    path = images_dir / name
    if not path.is_file():
        raise FileNotFoundError(f"本地图片不存在：{name}")
    return path.read_bytes()


def decode_raster(data: bytes) -> np.ndarray:
    """把图片字节解码成 RGB 数组（形状 (高, 宽, 3)）。"""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(BytesIO(data)) as handle:
            rgb = handle.convert("RGB")
            return np.asarray(rgb, dtype=np.uint8)
    except UnidentifiedImageError as exc:
        raise UnsupportedImage(f"无法解码的图片格式：{exc}") from exc


__all__ = [
    "UnsupportedImage",
    "decode_data_uri",
    "decode_raster",
    "load_image_bytes",
]

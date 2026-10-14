"""测试共用的小工具：解码演示图的 data URI。

放在单独模块里，是因为「演示图是 PNG」这件事现在被多个测试文件依赖
（平台测试查渲染，接口测试查线格式），工具散在各处容易走样。
"""

from __future__ import annotations

import base64
import io

from PIL import Image


def decode_png(data_uri: str) -> Image.Image:
    """把 `data:image/png;base64,...` 解成已加载到内存的 PIL 图像。

    刻意调用 `convert("RGB")`：它会强制把像素读出来，
    这样即使 `BytesIO` 已经关闭也能继续使用返回的图像。
    """
    header, _, payload = data_uri.partition(",")
    if not header.startswith("data:image/png"):
        raise AssertionError(f"不是 PNG data URI：{header[:40]!r}")
    if not payload:
        raise AssertionError("PNG data URI 没有内容")
    return Image.open(io.BytesIO(base64.b64decode(payload))).convert("RGB")


def darkest_pixel(image: Image.Image) -> int:
    """整图最暗像素的灰度值，用来判断「到底画没画字」。"""
    return min(image.convert("L").getdata())


__all__ = ["darkest_pixel", "decode_png"]

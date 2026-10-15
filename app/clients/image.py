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
import io
import os
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageDraw, ImageFont

from app.clients.http_retry import post_with_retry
from app.errors import ImageGenerationError, VisionCrewError
from app.logging_setup import get_logger
from app.models.assets import ImageAsset, ImageRequest

logger = get_logger(__name__)

_SIZE_RE = re.compile(r"^\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*$")
_DEFAULT_SIZE = (1024, 1024)

#: 下载服务商图片的超时。比生成超时短得多：这只是取一个几十 KB 的文件，
#: 不应该和「等模型出图」共用一个宽松上限。
_REMOTE_DOWNLOAD_TIMEOUT = 60.0


def parse_size(size: str) -> tuple[int, int]:
    """解析 "1024x1536"。无法识别时回退到 1024x1024 而不是崩溃。"""
    matched = _SIZE_RE.match(size or "")
    if not matched:
        return _DEFAULT_SIZE
    width, height = int(matched.group(1)), int(matched.group(2))
    if width <= 0 or height <= 0:
        return _DEFAULT_SIZE
    return width, height


#: 演示图配色。刻意用高对比度的深色文字配浅色底，
#: 这样 V0.3 的文字可读性检查才是「真的在量一张合格的图」。
_DEFAULT_PALETTE: dict[str, tuple[int, int, int]] = {
    "background": (238, 246, 241),
    "title": (30, 82, 58),
    "body": (62, 88, 74),
    "accent": (176, 74, 28),
    "muted": (108, 128, 118),
}

#: 渲染中文所需字体，按优先级尝试。缺字体时退回 Pillow 内置位图字体。
_FONT_FILES = (
    "msyh.ttc",
    "msyhbd.ttc",
    "simhei.ttf",
    "Deng.ttf",
    "simsun.ttc",
    "NotoSansCJK-Regular.ttc",
    "wqy-zenhei.ttc",
    "DejaVuSans.ttf",
)

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def parse_hex_color(value: object) -> tuple[int, int, int] | None:
    """解析 `#rrggbb`；不合法返回 None 而不是抛异常。

    品牌色来自用户输入，写错一个字符不该让整次生成失败。
    （公开而非私有：品牌一致性评分也要用它解析档案里的品牌色。）
    """
    matched = _HEX_RE.match(str(value).strip())
    if not matched:
        return None
    digits = matched.group(1)
    return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))


@lru_cache(maxsize=1)
def _font_path() -> Path | None:
    """找一个可用的 TrueType 字体文件。结果缓存，避免反复扫目录。"""
    directories: list[Path] = []
    windows_dir = os.environ.get("WINDIR")
    if windows_dir:
        directories.append(Path(windows_dir) / "Fonts")
    directories.extend(
        [
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path("/System/Library/Fonts"),
            Path.home() / ".fonts",
        ]
    )
    for name in _FONT_FILES:
        for directory in directories:
            if not directory.is_dir():
                continue
            direct = directory / name
            if direct.is_file():
                return direct
            try:
                found = next(directory.rglob(name), None)
            except OSError:
                found = None
            if found is not None:
                return found
    return None


@lru_cache(maxsize=32)
def _load_font(size_px: int) -> ImageFont.ImageFont:
    """按像素大小加载字体；拿不到 TrueType 时退回内置字体。"""
    path = _font_path()
    if path is not None:
        try:
            return ImageFont.truetype(str(path), size_px)
        except OSError:
            pass
    return ImageFont.load_default()


def _font_size(font: ImageFont.ImageFont, fallback: int) -> int:
    """取字号。Pillow 内置位图字体没有 `.size`，用调用方给的估计值兜底。"""
    size = getattr(font, "size", None)
    return size if isinstance(size, int) and size > 0 else max(1, fallback)


def _advance(font: ImageFont.ImageFont, fallback: int, spacing: float = 1.3) -> int:
    """一行文字推进的纵向高度 = 字号 × 行距。

    注意是乘**字号**而不是乘画面尺寸：早先把比例误乘到了画面上，
    得到一个 6px 的行距，多行标题会叠在一起。
    """
    return int(_font_size(font, fallback) * spacing)


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: float,
    *,
    max_lines: int,
) -> list[str]:
    """按像素宽度折行；超出行数上限时截断并加省略号。

    中英文混排没有天然断词点，所以按**字符**累加试探宽度——
    中文场景下这比按空格分词稳。超长标题真的会被截断，
    而这正是图文一致性评审要抓的「文案没能完整上到图上」。
    """
    cleaned = " ".join(str(text).split())
    if not cleaned or max_lines <= 0:
        return []

    lines: list[str] = []
    current = ""
    overflowed = False
    for char in cleaned:
        candidate = current + char
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
            continue
        lines.append(current)
        if len(lines) >= max_lines:
            current = char
            overflowed = True
            break
        current = char

    if current:
        lines.append(current)

    # 孤字控制：末行只剩一两个字时（例如「…保温12小 / 时」），把末两行合并后
    # 重新均分。观感差很多，而这是贪婪折行天生会踩的坑。
    # 重新均分后两行都比原来短，一定不会超出宽度。
    #
    # 只在**没有溢出**时做：溢出时末行本来就要被省略号改写。
    # 注意别写成 `for...else` 里 return —— 自然折行结束时走的是 else 分支，
    # 会把这段逻辑整个跳过（踩过一次：改了修复却毫无效果）。
    if not overflowed and len(lines) > 1 and len(lines[-1]) * 2 < len(lines[-2]):
        merged = lines[-2] + lines[-1]
        half = len(merged) // 2
        lines[-2], lines[-1] = merged[:half], merged[half:]

    if overflowed:
        if len(lines) > max_lines:
            lines = lines[:max_lines]
        placed = sum(len(line) for line in lines)
        if placed < len(cleaned) and lines:
            last = lines[-1]
            while last and draw.textlength(last + "…", font=font) > max_width:
                last = last[:-1]
            lines[-1] = (last + "…") if last else "…"
    return lines


#: 叠在真实照片上时用的文字配色。
#:
#: `_DEFAULT_PALETTE` 是为**浅色底板**设计的（标题是深绿 30,82,58）。
#: 直接把它压到深色底衬上等于深色压深色 —— 实测标题区对比度只有 2.24:1，
#: 加了底衬却依然过不了自家 3:1 的可读性检查。所以叠图走这一套浅色文字。
_OVERLAY_PALETTE: dict[str, tuple[int, int, int]] = {
    "title": (255, 255, 255),
    "body": (233, 238, 234),
    "muted": (198, 208, 201),
}


def _fit_background(payload: bytes, width: int, height: int) -> Image.Image:
    """把底图按「覆盖并居中裁剪」缩放到目标尺寸。

    **不能用拉伸**：真实生成图的宽高比和平台规格几乎不会一致
    （实测智谱对 1024x1536 返回 1024x1536，而电商主图要 1024x1024），
    直接 resize 会把产品压扁变形。
    """
    with Image.open(io.BytesIO(payload)) as source:
        image = source.convert("RGB")
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (
            max(width, int(round(image.width * scale))),
            max(height, int(round(image.height * scale))),
        ),
        Image.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def _stroke_width(font_size: int) -> int:
    """文字描边宽度（像素），**按字号缩放**。

    真实照片的亮度不可控，文字必须有自带的对比度来源。这里选描边而不是
    铺深色底衬：底衬虽然也能让指标达标，但会在照片上横出一条突兀的暗带，
    而营销素材首先要能看。描边是社交媒体图的通行做法，画面完全不受影响。

    按字号而不是图片尺寸缩放：固定 4px 描边在 73px 标题上正合适，
    压到 38px 副标题上就糊成一团了。
    """
    return max(1, round(font_size * 0.055))


def render_placeholder_png_bytes(
    platform: str,
    size: str,
    *,
    headline: str = "",
    sub_headline: str = "",
    cta: str = "",
    product_name: str = "",
    brand_colors: list[str] | None = None,
    background: bytes | None = None,
) -> bytes:
    """渲染一张营销主图，返回 PNG 字节：**底板 + 文案排版**。

    两种底板：
    - 不传 `background`：用品牌色纯色底板（演示/降级路径）；
    - 传 `background`：用真实图像生成的底图，并在文案区加渐变深色底衬。

    为什么一定要把文案画上去：V0.3 的图文评审要靠 OCR 从图里认字，
    核对产品名/标题/行动号召是否真的出现在图上。只让生图模型出背景、
    不叠字，一致性检查必然 0 分 —— 而且一张没有文案的图本来也不是营销素材。
    """
    width, height = parse_size(size)
    scale = min(width, height)
    palette = dict(_DEFAULT_PALETTE)
    for raw in brand_colors or []:
        parsed = parse_hex_color(raw)
        if parsed is not None:
            palette["accent"] = parsed
            break
    if background:
        # 有真实底图时会铺深色底衬，文字必须换成浅色，否则深色压深色
        palette.update(_OVERLAY_PALETTE)

    if background:
        image = _fit_background(background, width, height)
    else:
        image = Image.new("RGB", (width, height), palette["background"])
    draw = ImageDraw.Draw(image)

    margin = max(10, int(scale * 0.06))
    available = max(40, width - margin * 2)

    # 字号一律按 min(宽,高) 缩放，保证横竖版观感一致。
    # 最小值都取得比 2% 的「可读性下限」略高——演示图本来就该是一张合格的营销图，
    # 不该被自家的可读性检查判为不合格。
    brand_size = max(12, int(scale * 0.036))
    title_size = max(18, int(scale * 0.072))
    sub_size = max(12, int(scale * 0.038))
    cta_size = max(12, int(scale * 0.040))
    tag_size = max(11, int(scale * 0.034))

    # 先折行、再算总高度，最后整体垂直居中。
    # 内容全挤在顶部时，1024x1536 的竖版图下面会空掉七成，像没画完。
    brand_text = product_name.strip()
    brand_font = _load_font(brand_size)
    title_font = _load_font(title_size)
    sub_font = _load_font(sub_size)
    cta_font = _load_font(cta_size)

    title_text = headline.strip() or brand_text or platform
    title_lines = _wrap_text(draw, title_text, title_font, available, max_lines=3)
    sub_lines = (
        _wrap_text(draw, sub_headline, sub_font, available, max_lines=2)
        if sub_headline.strip()
        else []
    )

    cta_text = (cta.strip() or "立即了解")[:16]
    pad_x, pad_y = int(scale * 0.030), int(scale * 0.016)
    text_width = draw.textlength(cta_text, font=cta_font)
    text_height = _font_size(cta_font, cta_size)
    button_height = text_height + pad_y * 2

    brand_advance = _advance(brand_font, brand_size, 1.45) if brand_text else 0
    # 行距放宽到 1.45：折行处太挤时，OCR 会把下一行的首字符并进上一行的框里
    # （实测读到 '230克轻量随行，1' 这种把下行的 1 粘过来的结果），
    # 进而让「标题是否完整上图」的判定失败。行距比字号本身更影响识别。
    title_advance = _advance(title_font, title_size, 1.45)
    sub_advance = _advance(sub_font, sub_size, 1.42)
    gap_before_sub = int(scale * 0.018)
    gap_before_cta = int(scale * 0.032)

    content_height = brand_advance + title_advance * len(title_lines) + gap_before_cta + button_height
    if sub_lines:
        content_height += gap_before_sub + sub_advance * len(sub_lines)

    cursor = max(margin, (height - content_height) // 2)
    cta_top = min(cursor + content_height - button_height, height - margin - button_height)

    # 真实照片上的文字用**描边**保证可读性，而不是铺一条深色横带。
    #
    # 走过一段弯路：先做的是「在文案区铺一层竖向渐变深色底衬」，指标达标了
    # （可读性 100），但画面上横着一条突兀的暗带，像贴了块黑纸 —— 营销素材
    # 首先得能看。描边是社交媒体图的通行做法：照片完全不动，只在字周围加一圈
    # 深色轮廓，既保证「文字框内部的 10/90 分位对比度」，又不破坏画面。
    def put(text: str, xy: tuple[int, int], font, fill, *, size: int, stroke: bool = True) -> None:
        width = _stroke_width(size) if (background and stroke) else 0
        if width:
            draw.text(xy, text, font=font, fill=fill,
                      stroke_width=width, stroke_fill=(0, 0, 0))
        else:
            draw.text(xy, text, font=font, fill=fill)

    # 品牌行：产品名。图文一致性会核对它是否真的出现在图上。
    if brand_text:
        put(brand_text, (margin, cursor), brand_font, palette["muted"], size=brand_size)
        cursor += brand_advance

    # 主标题
    for line in title_lines:
        put(line, (margin, cursor), title_font, palette["title"], size=title_size)
        cursor += title_advance

    # 副标题
    if sub_lines:
        cursor += gap_before_sub
        for line in sub_lines:
            put(line, (margin, cursor), sub_font, palette["body"], size=sub_size)
            cursor += sub_advance

    # CTA 按钮：文字色按底色亮度选，保证对比度足够被识别
    accent = palette["accent"]
    brightness = (accent[0] * 299 + accent[1] * 587 + accent[2] * 114) / 1000
    draw.rounded_rectangle(
        (margin, cta_top, margin + text_width + pad_x * 2, cta_top + button_height),
        radius=max(4, int(scale * 0.014)),
        fill=accent,
    )
    put(
        cta_text,
        (margin + pad_x, cta_top + pad_y),
        cta_font,
        (255, 255, 255) if brightness < 150 else (20, 20, 20),
        size=cta_size,
        stroke=False,   # 按钮本身就是对比来源，再加描边会糊成重影
    )

    # 平台标签放**右上角**而不是右下角：右下角会被服务商的水印
    # （智谱 CogView 固定在右下角打「AI生成」）压住，两者叠在一起谁也看不清。
    tag = str(platform).strip()
    if tag:
        tag_font = _load_font(tag_size)
        tag_width = draw.textlength(tag, font=tag_font)
        tag_fill = (255, 255, 255) if background else palette["muted"]
        put(
            tag,
            (max(margin, int(width - margin - tag_width)), margin),
            tag_font,
            tag_fill,
            size=tag_size,
        )

    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _to_data_uri(payload: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(payload).decode("ascii")


def render_placeholder_png(
    platform: str,
    size: str,
    *,
    headline: str = "",
    sub_headline: str = "",
    cta: str = "",
    product_name: str = "",
    brand_colors: list[str] | None = None,
) -> str:
    """渲染演示图并返回内联 data URI。

    适合单元测试与需要「一张自包含图片」的场景。
    正式流程请用 `persist_placeholder` —— 它把图落到磁盘，
    历史记录里就不必再内联几十 KB 的 base64。
    """
    return _to_data_uri(
        render_placeholder_png_bytes(
            platform,
            size,
            headline=headline,
            sub_headline=sub_headline,
            cta=cta,
            product_name=product_name,
            brand_colors=brand_colors,
        )
    )


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _decode_base64_image(encoded: str) -> bytes:
    """解出 base64 图片字节。有些实现会带上 data URI 前缀，这里统一剥掉。"""
    raw = encoded.split(",", 1)[-1] if encoded.startswith("data:") else encoded
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageGenerationError(f"图像 base64 解码失败：{exc}") from exc
    if not data:
        raise ImageGenerationError("图像 base64 内容为空")
    return data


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


def render_request_placeholder_bytes(request: ImageRequest) -> bytes:
    """按一次图像请求渲染占位图，把随请求带下来的文案一起画进去。"""
    return render_placeholder_png_bytes(
        request.platform,
        request.size,
        headline=request.headline,
        sub_headline=request.sub_headline,
        cta=request.cta,
        product_name=request.product_name,
        brand_colors=request.brand_colors,
    )


def render_request_placeholder(request: ImageRequest) -> str:
    """按一次图像请求渲染占位图，返回内联 data URI。"""
    return _to_data_uri(render_request_placeholder_bytes(request))


def persist_placeholder(request: ImageRequest, images_dir: Path | None) -> str:
    """渲染占位图并落盘，返回可访问的 URL。

    优先写成 `/generated/<name>.png` 而不是内联 data URI。这不是洁癖：
    实测一条演示记录 233 KB 里 **95%** 是内联的 base64 展示图，而历史列表
    接口会把每条记录完整解析一遍——代价随历史总量线性增长、与 limit 无关。
    落盘后单条记录回落到约 11 KB，列表接口也一起变便宜。

    附带好处是演示路径与真实图像路径**收敛到同一种形式**（都是
    `/generated/<文件>`），少一条要分别维护的分叉；OCR 客户端本来就支持
    读本地文件。

    没有可写目录（纯内存场景、单元测试）或写盘失败时退回 data URI——
    磁盘问题不该让「至少还有张图能看」这件事也丢掉。
    """
    payload = render_request_placeholder_bytes(request)
    if images_dir is not None:
        try:
            images_dir.mkdir(parents=True, exist_ok=True)
            path = images_dir / f"{uuid4().hex}.png"
            path.write_bytes(payload)
            return f"/generated/{path.name}"
        except OSError as exc:
            logger.warning("占位图写盘失败，已退回内联 data URI：%s", exc)
    return _to_data_uri(payload)


class DemoImageClient:
    """不调用外部接口，渲染内置 PNG 占位图（带真实文案）。"""

    def __init__(self, reason: str = "", *, images_dir: Path | None = None) -> None:
        self.reason = reason
        self._images_dir = images_dir

    async def generate(self, request: ImageRequest) -> ImageAsset:
        return ImageAsset(
            status="demo",
            image_url=persist_placeholder(request, self._images_dir),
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

            image_url = await self._resolve_image_url(self._first_item(body), request)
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
            fallback_image_url=persist_placeholder(request, self._images_dir),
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

    async def _resolve_image_url(self, item: dict[str, Any], request: ImageRequest) -> str:
        url = item.get("url")
        if isinstance(url, str) and url.strip():
            url = url.strip()
            payload = await self._download_remote(url)
            if payload is None:
                # 回退：至少链接有效期内还能显示，比整张图标记失败强
                return url
            return self._persist_composed(payload, request)

        encoded = item.get("b64_json")
        if isinstance(encoded, str) and encoded.strip():
            return self._persist_composed(_decode_base64_image(encoded), request)

        raise ImageGenerationError("图像接口既未返回 url 也未返回 b64_json")

    async def _download_remote(self, url: str) -> bytes | None:
        """下载服务商返回的远程图片。

        **为什么必须下载**：多数服务商返回的是**带签名的临时 URL**，
        原实现直接透传，于是链接一过期记录里的图就全失效了。
        智谱 CogView 实测有效期为 6 天（URL 里的 `Expires=` 参数），
        过期后不仅前端 `<img>` 拉不到图，图文评审也会因为取不到图而失败。

        :returns: 图片字节；失败返回 None（由调用方决定如何回退）
        """
        try:
            response = await self._http.get(url, timeout=_REMOTE_DOWNLOAD_TIMEOUT)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - 下载失败不值得让整张图失败
            logger.warning("下载远程图片失败，回退为原始 URL：%s", exc)
            return None

        data = response.content
        if not data:
            logger.warning("远程图片内容为空，回退为原始 URL")
            return None
        return data

    def _persist_composed(self, payload: bytes, request: ImageRequest) -> str:
        """把文案叠到底图上再落盘，返回站内路径。

        **为什么在客户端里叠字**：`DemoImageClient` 走的降级路径本来就是
        「渲染一张带文案的营销主图」，真实接口若只返回一张纯背景照，
        两者产出的东西就不是一回事了 —— 图文一致性会判 0 分，
        而且一张没有文案的图也不是可投放的营销素材。
        """
        try:
            payload = render_placeholder_png_bytes(
                request.platform,
                request.size,
                headline=request.headline,
                sub_headline=request.sub_headline,
                cta=request.cta,
                product_name=request.product_name,
                brand_colors=request.brand_colors,
                background=payload,
            )
        except Exception as exc:  # noqa: BLE001 - 叠字失败不该丢掉已经拿到的图
            logger.warning("文案叠加失败，改用原始底图：%s", exc)

        self._images_dir.mkdir(parents=True, exist_ok=True)
        # 按魔数定后缀：服务商给的 URL 后缀未必可信（实测有 `.png` 实为 JPEG）
        path = self._images_dir / f"{uuid4().hex}{_sniff_extension(payload)}"
        try:
            path.write_bytes(payload)
        except OSError as exc:
            raise ImageGenerationError(f"图像写入磁盘失败：{exc}") from exc
        return f"/generated/{path.name}"

    async def aclose(self) -> None:
        return None


__all__ = [
    "DemoImageClient",
    "OpenAICompatibleImageClient",
    "parse_hex_color",
    "parse_size",
    "persist_placeholder",
    "render_placeholder_png",
    "render_placeholder_png_bytes",
    "render_request_placeholder",
    "render_request_placeholder_bytes",
]

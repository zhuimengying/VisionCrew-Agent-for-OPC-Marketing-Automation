"""素材与图像相关的数据模型。

字段名刻意与原实现保持一致（`image.image_url`、`image.status`、`size` 等），
这样前端不需要为了重构而改写。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.vision import PlatformVisionReview

#: success=真实生成成功；demo=未配置图像接口，使用内置占位图；failed=调用失败
ImageStatus = Literal["success", "demo", "failed"]


class ImageRequest(BaseModel):
    """一次图像生成请求。做成对象而不是散参数，便于后续加 seed/参考图等字段。"""

    prompt: str
    platform: str
    size: str
    negative_prompt: str = ""

    #: 以下字段把文案一起带到图像客户端。真实接口可以用它们拼提示词；
    #: 演示客户端直接用它们把字画进图里——这样 V0.3 的图文评审
    #: 在离线演示下也有真实的图可评，而不是对着一张空白占位图算分。
    headline: str = ""
    sub_headline: str = ""
    cta: str = ""
    product_name: str = ""
    brand_colors: list[str] = Field(default_factory=list)


class ImageAsset(BaseModel):
    status: ImageStatus = "demo"
    image_url: str | None = None
    source: str = "demo"
    prompt: str | None = None
    error: str | None = None
    elapsed_ms: int | None = None
    #: 调用失败时仍给出占位图，保证前端有东西可展示；
    #: 它与 image_url 分开存放，避免把「失败」伪装成「成功」。
    fallback_image_url: str | None = None


class PlatformAsset(BaseModel):
    """单个平台的成品素材。

    字段刻意命名为 `copy_text` 而不是 `copy`：`BaseModel` 自带同名方法，
    直接叫 `copy` 会遮蔽它并触发 Pydantic 的 UserWarning。
    对外通过别名序列化成 `copy`，因此原接口契约与历史记录文件都不受影响。
    """

    # serialize_by_alias 必须显式打开：pydantic 的 model_dump()/model_dump_json()
    # 默认 by_alias=False，而 FastAPI 序列化响应时用 by_alias=True。
    # 不统一的话同一个模型会出现两种落盘格式——文件里是 copy_text、接口里是 copy，
    # 而 data/ 下的记录正是后续论文实验的数据来源，格式必须与接口一致。
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    platform: str
    size: str
    #: 该平台建议的标题字数上限。作为**数据**下发而不是在服务端判断，
    #: 这样标题偏长属于可展示的提示，而不会和 warnings 里的降级告警混淆。
    title_max_chars: int = 0
    headline: str = ""
    copy_text: str = Field(default="", alias="copy")
    cta: str = "立即了解"
    visual_prompt: str = ""
    negative_prompt: str = ""
    layout: str = ""
    image: ImageAsset = Field(default_factory=ImageAsset)
    #: V0.3 的图文评审结果。None 表示这次没做图文评审（功能关闭或未接线）；
    #: 做过但 OCR 后端不可用时，这里是一个 ocr="unavailable" 的报告而不是 None，
    #: 好让使用者能区分「没评」和「想评但没条件评」。
    vision: PlatformVisionReview | None = None


__all__ = ["ImageAsset", "ImageRequest", "ImageStatus", "PlatformAsset"]

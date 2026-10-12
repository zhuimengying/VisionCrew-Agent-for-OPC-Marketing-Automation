from app.models.assets import PlatformAsset
from app.pipeline.quality import check_assets


def test_checks_title_limit_and_forbidden_terms() -> None:
    asset = PlatformAsset(
        platform="电商主图",
        size="1024x1024",
        title_max_chars=12,
        headline="这是一个超过十二字的标题内容",
        copy_text="全网第一，内部代号X",
    )

    warnings = check_assets({"电商主图": asset}, forbidden_words=["内部代号X"])

    assert any("标题超过" in warning for warning in warnings)
    assert any("禁用词" in warning for warning in warnings)
    assert any("绝对化" in warning for warning in warnings)

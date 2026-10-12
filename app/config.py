"""全局配置：唯一的事实来源。

设计要点：
- 所有可调参数集中在这里，业务代码不出现魔法数字或硬编码路径。
- 任何字段都能用同名大写环境变量或 .env 覆盖。
- 路径字段一律归一化为绝对路径，因此服务可以从任意工作目录启动。
- `describe()` 只暴露非敏感信息，可以安全地返回给 /api/health。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: 项目根目录（visioncrew/）。所有默认路径都以它为基准，
#: 避免依赖进程的当前工作目录。
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 应用 ----
    app_name: str = "VisionCrew-Agent"
    app_version: str = "1.0.0"
    log_level: str = "INFO"
    demo_mode: bool = False

    # ---- LLM ----
    llm_provider: str = "openai_compatible"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.7

    # ---- 图像生成（可选）----
    image_provider: str = "openai_compatible"
    image_api_base_url: str = ""
    image_api_key: str = ""
    image_model: str = ""
    image_timeout_seconds: float = 120.0
    image_max_retries: int = 1

    # ---- 运行参数 ----
    max_platforms: int = 4
    max_concurrent_images: int = 4
    history_limit: int = 100
    task_retention_hours: int = 24
    auth_token_hours: int = 24
    storage_backend: str = "json"
    optimization_enabled: bool = True
    optimization_score_threshold: int = 75
    optimization_max_iterations: int = 1
    #: 环境变量写法：CORS_ORIGINS='["https://example.com"]'
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # ---- 路径（始终为绝对路径）----
    data_dir: Path = PROJECT_ROOT / "data"
    sqlite_path: Path = PROJECT_ROOT / "data" / "visioncrew.db"
    static_dir: Path = PROJECT_ROOT / "static"

    @field_validator("data_dir", "static_dir", "sqlite_path", mode="after")
    @classmethod
    def _to_absolute(cls, value: Path) -> Path:
        """把相对路径按项目根目录展开，保证与启动位置无关。"""
        return value if value.is_absolute() else (PROJECT_ROOT / value).resolve()

    @field_validator("storage_backend", mode="after")
    @classmethod
    def _normalize_storage_backend(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"json", "sqlite"}:
            raise ValueError("storage_backend 只能是 json 或 sqlite")
        return normalized

    @field_validator("optimization_score_threshold")
    @classmethod
    def _validate_score_threshold(cls, value: int) -> int:
        if not 0 <= value <= 100:
            raise ValueError("optimization_score_threshold 必须在 0-100 之间")
        return value

    @field_validator("task_retention_hours")
    @classmethod
    def _validate_retention(cls, value: int) -> int:
        if value < 1:
            raise ValueError("task_retention_hours 必须大于 0")
        return value

    @field_validator("log_level", mode="after")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return value.strip().upper() or "INFO"

    # ------------------------------------------------------------------
    # 派生属性：把「是否可用」的判断收在一处，
    # 避免每个调用方各自去拼 `demo_mode or not api_key` 这类条件。
    # ------------------------------------------------------------------
    @property
    def images_dir(self) -> Path:
        return self.data_dir / "images"

    @property
    def llm_enabled(self) -> bool:
        """真实 LLM 是否可用；否则走演示数据。"""
        return not self.demo_mode and bool(self.llm_api_key.strip())

    @property
    def image_enabled(self) -> bool:
        """真实图像生成是否可用；否则使用内置 SVG 占位图。"""
        return (
            not self.demo_mode
            and bool(self.image_api_base_url.strip())
            and bool(self.image_api_key.strip())
            and bool(self.image_model.strip())
        )

    def ensure_directories(self) -> None:
        """创建运行期需要的目录。

        刻意做成显式调用而不是 import 期副作用：原实现里
        `IMAGE_DIR.mkdir()` 写在模块顶层，导致任何 import 都会建目录，
        测试和打包时都会产生意外文件。
        """
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir.mkdir(parents=True, exist_ok=True)

    def describe(self) -> dict[str, Any]:
        """可安全外发的能力描述，不含任何密钥。"""
        return {
            "app": self.app_name,
            "version": self.app_version,
            "demo_mode": self.demo_mode,
            "llm": {
                "provider": self.llm_provider,
                "enabled": self.llm_enabled,
                "model": self.llm_model,
            },
            "image": {
                "provider": self.image_provider,
                "enabled": self.image_enabled,
                "model": self.image_model,
            },
            "storage": {
                "backend": self.storage_backend,
                "sqlite_path": str(self.sqlite_path) if self.storage_backend == "sqlite" else None,
            },
            "tasks": {
                "async_enabled": True,
                "retention_hours": self.task_retention_hours,
            },
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程级单例。测试里可用 get_settings.cache_clear() 重置。"""
    return Settings()

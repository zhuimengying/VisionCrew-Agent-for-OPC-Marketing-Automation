"""共享测试夹具。"""

from __future__ import annotations

import shutil
from uuid import uuid4
from pathlib import Path
from typing import AsyncIterator, Iterator

import httpx
import pytest

from app.config import Settings
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TMP_ROOT = Path(__file__).resolve().parent / "_tmp"


@pytest.fixture
def work_dir() -> Iterator[Path]:
    """工作区内的临时目录。

    刻意不使用 pytest 的 tmp_path：它落在系统临时目录，而部分受限环境
    （例如带文件沙箱的开发机、某些 CI 容器）不允许写那里。
    """
    shutil.rmtree(TMP_ROOT, ignore_errors=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        yield TMP_ROOT
    finally:
        shutil.rmtree(TMP_ROOT, ignore_errors=True)


@pytest.fixture
def demo_settings(work_dir: Path) -> Settings:
    """演示模式配置：不读取 .env，不访问网络。"""
    return Settings(
        _env_file=None,
        demo_mode=True,
        data_dir=work_dir / "data",
        sqlite_path=work_dir / "data" / "visioncrew.db",
        static_dir=PROJECT_ROOT / "static",
    )


@pytest.fixture
async def app(demo_settings: Settings) -> AsyncIterator[object]:
    application = create_app(demo_settings)
    try:
        yield application
    finally:
        await application.state.container.aclose()


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        registered = await http_client.post(
            "/api/auth/register",
                json={"username": f"test-user-{uuid4().hex[:8]}", "password": "password123"},
        )
        http_client.headers["Authorization"] = f"Bearer {registered.json()['access_token']}"
        yield http_client


@pytest.fixture
def sample_payload() -> dict[str, object]:
    return {
        "product_name": "轻量便携咖啡杯",
        "product_info": "一款适合通勤、露营和办公室使用的保温咖啡杯，主打轻便防漏与长效保温。",
        "target_audience": "20-35 岁城市白领、咖啡爱好者",
        "brand_tone": "清爽、专业、有生活方式感",
        "platforms": ["小红书", "抖音", "电商主图"],
        "goal": "提升新品首购转化",
    }

"""组装根（composition root）。

「谁依赖谁」这件事只在这里决定一次。其他模块都通过构造函数接收依赖，
因此测试时可以把任意一个部件换成假实现，不需要 monkeypatch。

想换存储后端、换模型 Provider、加一个 Agent，改的都是这个文件。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.agents.copywriter import CopywriterAgent
from app.agents.optimizer import OptimizerAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.strategy import StrategyAgent
from app.agents.visual import VisualAgent
from app.clients.base import ImageClient, LLMClient, OCRClient
from app.clients.factory import build_image_client, build_llm_client, build_ocr_client
from app.config import Settings
from app.logging_setup import get_logger
from app.pipeline.background import BackgroundRunner
from app.pipeline.composer import AssetComposer
from app.pipeline.orchestrator import CampaignOrchestrator
from app.pipeline.vision_review import VisionReviewer
from app.storage.base import CampaignRepository
from app.storage.json_repo import JsonCampaignRepository
from app.storage.sqlite_repo import SqliteCampaignRepository
from app.api.tasks import TaskStore
from app.auth import AuthStore

logger = get_logger(__name__)


@dataclass(slots=True)
class AppContainer:
    """进程级共享依赖。放在 `app.state.container` 上供路由取用。"""

    settings: Settings
    http: httpx.AsyncClient
    llm: LLMClient
    image: ImageClient
    ocr: OCRClient
    orchestrator: CampaignOrchestrator
    #: 异步生成任务的受控执行器（并发上限 + 强引用 + 异常观测）
    background: BackgroundRunner
    repository: CampaignRepository
    task_store: TaskStore
    auth: AuthStore

    async def aclose(self) -> None:
        """释放资源。顺序与创建相反。"""
        # 先收后台任务：它们还在用 orchestrator 与仓储，必须跑完或被取消
        await self.background.aclose()
        await self.ocr.aclose()
        await self.image.aclose()
        await self.llm.aclose()
        await self.http.aclose()


def build_container(settings: Settings) -> AppContainer:
    settings.ensure_directories()

    # 整个进程共用一个连接池。原实现每次调用都新建 AsyncClient，
    # 在「5 个 Agent 串行 + N 个平台」的场景下丢掉了全部连接复用。
    http = httpx.AsyncClient(timeout=30.0)

    llm = build_llm_client(settings, http)
    image = build_image_client(settings, http)
    ocr = build_ocr_client(settings, http)

    logger.info(
        "模型层就绪：LLM=%s，Image=%s，OCR=%s（available=%s）",
        type(llm).__name__,
        type(image).__name__,
        type(ocr).__name__,
        ocr.available,
    )

    orchestrator = CampaignOrchestrator(
        strategy=StrategyAgent(llm),
        copywriter=CopywriterAgent(llm),
        visual=VisualAgent(llm),
        reviewer=ReviewerAgent(llm),
        optimizer=OptimizerAgent(llm),
        composer=AssetComposer(image, max_concurrent=settings.max_concurrent_images),
        vision_reviewer=VisionReviewer(
            ocr,
            enabled=settings.vision_review_enabled,
            min_font_ratio=settings.readability_min_font_ratio,
            min_contrast=settings.readability_min_contrast,
            match_threshold=settings.consistency_match_threshold,
            max_concurrent=settings.max_concurrent_images,
        ),
        optimization_enabled=settings.optimization_enabled,
        optimization_score_threshold=settings.optimization_score_threshold,
        optimization_max_iterations=settings.optimization_max_iterations,
    )
    repository: CampaignRepository
    if settings.storage_backend == "sqlite":
        repository = SqliteCampaignRepository(settings.sqlite_path)
    else:
        repository = JsonCampaignRepository(settings.data_dir)

    return AppContainer(
        settings=settings,
        http=http,
        llm=llm,
        image=image,
        ocr=ocr,
        orchestrator=orchestrator,
        background=BackgroundRunner(max_concurrent=settings.max_concurrent_tasks),
        repository=repository,
        task_store=TaskStore(settings.sqlite_path, settings.task_retention_hours),
        auth=AuthStore(settings.sqlite_path, settings.auth_token_hours),
    )


__all__ = ["AppContainer", "build_container"]

"""应用级共享容器的类型定义。

单独一个模块，是为了解开一个方向问题：`AppContainer` 原先定义在
`app/bootstrap.py`（组装根）里，于是 `app/api/deps.py` 必须
`from app.bootstrap import AppContainer` —— **api 层反过来依赖组装根**。
组装根本应是最上层，只有它依赖别人。

把类型提到这里之后，依赖方向变成：

    bootstrap（组装根） ──┐
                          ├──> container
    api（依赖注入取类型） ─┘

`container` 自己不依赖 api，也不依赖 bootstrap，所以再也没有来回。

**它只放类型与资源释放，不负责构造。** 谁装什么仍然全部在 `bootstrap.py`
里决定一次 —— 这是「想换 Provider 只改一个文件」这条承诺的落点。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.auth import AuthStore
from app.clients.base import ImageClient, LLMClient, OCRClient
from app.config import Settings
from app.pipeline.background import BackgroundRunner
from app.pipeline.orchestrator import CampaignOrchestrator
from app.storage.base import CampaignRepository
from app.storage.tasks import TaskStore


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


__all__ = ["AppContainer"]

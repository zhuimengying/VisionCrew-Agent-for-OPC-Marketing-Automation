"""FastAPI 依赖注入。

路由不自己 new 任何对象，只声明「我需要什么」，由这里从共享容器里取。
这样测试时可以塞入任意替身容器，不需要改路由代码。

用 Annotated 别名而不是默认参数写法，是为了让路由签名保持干净，
并且同一个依赖可以在多处复用而不重复声明。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.bootstrap import AppContainer
from app.auth import User
from app.config import Settings
from app.pipeline.orchestrator import CampaignOrchestrator
from app.storage.base import CampaignRepository


def get_container(request: Request) -> AppContainer:
    """取出应用级容器。"""
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise RuntimeError(
            "应用容器未初始化。请使用 app.main.create_app() 构造应用，"
            "而不是直接实例化 FastAPI。"
        )
    return container


ContainerDep = Annotated[AppContainer, Depends(get_container)]


def get_settings(container: ContainerDep) -> Settings:
    return container.settings


def get_orchestrator(container: ContainerDep) -> CampaignOrchestrator:
    return container.orchestrator


def get_repository(container: ContainerDep) -> CampaignRepository:
    return container.repository


SettingsDep = Annotated[Settings, Depends(get_settings)]
OrchestratorDep = Annotated[CampaignOrchestrator, Depends(get_orchestrator)]
RepositoryDep = Annotated[CampaignRepository, Depends(get_repository)]


def get_current_user(request: Request, container: ContainerDep) -> User:
    authorization = request.headers.get("Authorization", "")
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="需要 Bearer 令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = container.auth.resolve(credentials.strip())
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="令牌无效或已过期",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def get_optional_current_user(request: Request, container: ContainerDep) -> User | None:
    authorization = request.headers.get("Authorization", "")
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None
    return container.auth.resolve(credentials.strip())


OptionalCurrentUserDep = Annotated[User | None, Depends(get_optional_current_user)]

__all__ = [
    "ContainerDep",
    "OrchestratorDep",
    "RepositoryDep",
    "SettingsDep",
    "get_container",
    "get_orchestrator",
    "get_repository",
    "get_settings",
    "CurrentUserDep",
    "get_current_user",
    "OptionalCurrentUserDep",
    "get_optional_current_user",
]

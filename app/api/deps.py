"""FastAPI 依赖注入。

路由不自己 new 任何对象，只声明「我需要什么」，由这里从共享容器里取。
这样测试时可以塞入任意替身容器，不需要改路由代码。

用 Annotated 别名而不是默认参数写法，是为了让路由签名保持干净，
并且同一个依赖可以在多处复用而不重复声明。

**关于粒度的取舍**：这里只保留 `ContainerDep` 与两个当前用户依赖。
曾经还提供 `SettingsDep` / `OrchestratorDep` / `RepositoryDep` /
`OptionalCurrentUserDep` 四个细粒度别名，但没有任何路由用过它们 ——
路由一律直接 `container.settings` 这样取。留着一组没人用的别名，只会让
后来者猜「到底该用哪一种」，所以删掉，保持一种写法。

（顺带消掉一个隐患：这里的 `get_settings` 与 `config.get_settings`
同名但语义不同 —— 一个返回容器里的配置，一个是进程级单例。
现在前者不存在了。）
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.auth import User
from app.container import AppContainer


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


__all__ = [
    "ContainerDep",
    "CurrentUserDep",
    "get_container",
    "get_current_user",
]

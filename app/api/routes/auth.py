"""用户注册、登录与当前用户接口。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import ContainerDep, CurrentUserDep
from app.auth import User

router = APIRouter(prefix="/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class UserView(BaseModel):
    id: str
    username: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserView


def _user_view(user: User) -> UserView:
    return UserView(id=user.id, username=user.username)


def _issue(container: ContainerDep, user: User, token: str) -> TokenResponse:
    return TokenResponse(
        access_token=token,
        expires_in=container.settings.auth_token_hours * 3600,
        user=_user_view(user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: Credentials, container: ContainerDep) -> TokenResponse:
    try:
        user = container.auth.register(payload.username, payload.password)
        logged_in, token = container.auth.login(payload.username, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _issue(container, logged_in or user, token)


@router.post("/login", response_model=TokenResponse)
async def login(payload: Credentials, container: ContainerDep) -> TokenResponse:
    try:
        user, token = container.auth.login(payload.username, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc), headers={"WWW-Authenticate": "Bearer"}) from exc
    return _issue(container, user, token)


@router.get("/me", response_model=UserView)
async def me(user: CurrentUserDep) -> UserView:
    return _user_view(user)


__all__ = ["router"]

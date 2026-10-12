import pytest
from uuid import uuid4

from app.auth import AuthStore


def test_register_login_and_resolve(work_dir) -> None:
    store = AuthStore(work_dir / f"auth-{uuid4().hex}.db")
    user = store.register("alice", "password123")
    logged_in, token = store.login("alice", "password123")

    assert logged_in == user
    assert store.resolve(token) == user


def test_rejects_duplicate_and_bad_credentials(work_dir) -> None:
    store = AuthStore(work_dir / f"auth-{uuid4().hex}.db")
    store.register("alice", "password123")
    with pytest.raises(ValueError, match="已存在"):
        store.register("alice", "password456")
    with pytest.raises(ValueError, match="用户名或密码错误"):
        store.login("alice", "wrongpass")


def test_rejects_short_credentials(work_dir) -> None:
    store = AuthStore(work_dir / f"auth-{uuid4().hex}.db")
    with pytest.raises(ValueError):
        store.register("ab", "short")

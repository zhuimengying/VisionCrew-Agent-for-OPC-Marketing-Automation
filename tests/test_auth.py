import sqlite3
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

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


def _session_hashes(path) -> set[str]:
    with sqlite3.connect(path) as db:
        return {row[0] for row in db.execute("SELECT token_hash FROM auth_sessions")}


def test_login_purges_expired_sessions(work_dir) -> None:
    """过期的会话行必须被清掉，否则 auth_sessions 只增不减。

    resolve() 一直会正确拒绝过期 token，所以这个泄漏在没有专门断言时
    完全看不出来 —— 表会一直涨，但功能测试全绿。

    这里刻意**不用总数**做断言：删掉几条、又插入一条，总数可能恰好不变，
    那样的断言会永远通过却什么也没验证。
    """
    path = work_dir / f"auth-{uuid4().hex}.db"
    store = AuthStore(path)
    store.register("alice", "password123")
    _, first_token = store.login("alice", "password123")

    expired_stamp = (datetime.now() - timedelta(hours=1)).isoformat()
    with sqlite3.connect(path) as db:
        for index in range(3):
            db.execute(
                "INSERT INTO auth_sessions VALUES (?, ?, ?)",
                (f"expired-{index}", "someone", expired_stamp),
            )
    assert len(_session_hashes(path)) == 4

    store.login("alice", "password123")

    remaining = _session_hashes(path)
    assert not any(h.startswith("expired-") for h in remaining), "过期会话没有被清掉"
    assert len(remaining) == 2, "应当只剩首次登录的有效会话 + 本次新插入的"
    # 清过期不该误伤仍然有效的会话
    assert store.resolve(first_token) is not None


def test_expired_token_is_rejected(work_dir) -> None:
    """清理只是「顺手」，正确性仍靠 resolve() 判断，两者不可互相替代。"""
    path = work_dir / f"auth-{uuid4().hex}.db"
    store = AuthStore(path)
    store.register("alice", "password123")
    _, token = store.login("alice", "password123")

    import hashlib

    expired = (datetime.now() - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
            (expired, hashlib.sha256(token.encode()).hexdigest()),
        )

    assert store.resolve(token) is None

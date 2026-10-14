"""轻量本地认证存储：PBKDF2 密码哈希 + SQLite 会话令牌。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


@dataclass(frozen=True)
class User:
    id: str
    username: str


class AuthStore:
    def __init__(self, database_path: Path, token_hours: int = 24) -> None:
        self._path = Path(database_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._token_hours = token_hours
        with sqlite3.connect(self._path) as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS auth_users (
                id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL, created_at TEXT NOT NULL)"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES auth_users(id))"""
            )

    @staticmethod
    def _hash_password(password: str, salt: bytes | None = None) -> str:
        salt = salt or secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
        return f"{salt.hex()}:{digest.hex()}"

    @classmethod
    def _verify_password(cls, password: str, encoded: str) -> bool:
        salt_hex, digest_hex = encoded.split(":", 1)
        candidate = cls._hash_password(password, bytes.fromhex(salt_hex)).split(":", 1)[1]
        return hmac.compare_digest(candidate, digest_hex)

    def register(self, username: str, password: str) -> User:
        if len(username.strip()) < 3 or len(password) < 8:
            raise ValueError("用户名至少 3 个字符，密码至少 8 个字符")
        user_id = secrets.token_hex(16)
        try:
            with sqlite3.connect(self._path) as db:
                db.execute(
                    "INSERT INTO auth_users VALUES (?, ?, ?, ?)",
                    (user_id, username.strip(), self._hash_password(password), datetime.now().isoformat()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("用户名已存在") from exc
        return User(user_id, username.strip())

    def login(self, username: str, password: str) -> tuple[User, str]:
        with sqlite3.connect(self._path) as db:
            row = db.execute(
                "SELECT id, username, password_hash FROM auth_users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
        if row is None or not self._verify_password(password, row[2]):
            raise ValueError("用户名或密码错误")
        token = secrets.token_urlsafe(32)
        expires = datetime.now() + timedelta(hours=self._token_hours)
        with sqlite3.connect(self._path) as db:
            # 顺手清掉过期会话。没有这一步，auth_sessions 就只增不减 ——
            # resolve() 会正确拒绝过期 token，但行会一直留在表里。
            # 放在登录路径上是刻意的：这里本来就是低频写操作，
            # 不值得为一个清理动作引入后台任务。
            # 字符串比较成立是因为写入统一用 isoformat()，同格式下字典序即时间序。
            db.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?",
                (datetime.now().isoformat(),),
            )
            db.execute(
                "INSERT INTO auth_sessions VALUES (?, ?, ?)",
                (hashlib.sha256(token.encode()).hexdigest(), row[0], expires.isoformat()),
            )
        return User(row[0], row[1]), token

    def resolve(self, token: str | None) -> User | None:
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with sqlite3.connect(self._path) as db:
            row = db.execute(
                """SELECT u.id, u.username, s.expires_at
                FROM auth_sessions s JOIN auth_users u ON u.id=s.user_id
                WHERE s.token_hash = ?""",
                (token_hash,),
            ).fetchone()
        if row is None or datetime.fromisoformat(row[2]) <= datetime.now():
            return None
        return User(row[0], row[1])


__all__ = ["AuthStore", "User"]

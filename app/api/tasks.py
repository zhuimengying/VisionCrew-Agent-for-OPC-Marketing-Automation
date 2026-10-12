"""单进程异步任务状态表。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable
from uuid import uuid4
from datetime import timedelta


@dataclass
class TaskRecord:
    id: str
    user_id: str | None = None
    status: str = "queued"
    created_at: datetime = field(default_factory=datetime.now)
    result: Any = None
    error: str | None = None


class TaskStore:
    def __init__(self, database_path=None, retention_hours: int = 24) -> None:
        self._tasks: dict[str, TaskRecord] = {}
        self._path = database_path
        self._retention_hours = retention_hours
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self._path) as connection:
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS async_tasks (
                    id TEXT PRIMARY KEY, user_id TEXT, status TEXT NOT NULL,
                    created_at TEXT NOT NULL, result TEXT, error TEXT)"""
                )
                columns = {row[1] for row in connection.execute("PRAGMA table_info(async_tasks)")}
                if "user_id" not in columns:
                    connection.execute("ALTER TABLE async_tasks ADD COLUMN user_id TEXT")

    def create(self, user_id: str | None = None) -> TaskRecord:
        self.cleanup()
        task = TaskRecord(id=uuid4().hex, user_id=user_id)
        self._tasks[task.id] = task
        self._persist(task)
        return task

    def get(self, task_id: str, user_id: str | None = None) -> TaskRecord | None:
        task = self._tasks.get(task_id)
        if task is not None:
            return task if user_id is None or task.user_id == user_id else None
        if self._path is None:
            return None
        with sqlite3.connect(self._path) as connection:
            row = connection.execute(
                "SELECT id,user_id,status,created_at,result,error FROM async_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        if row is None or (user_id is not None and row[1] != user_id):
            return None
        task = TaskRecord(
            id=row[0],
            user_id=row[1],
            status=row[2],
            created_at=datetime.fromisoformat(row[3]),
            result=json.loads(row[4]) if row[4] else None,
            error=row[5],
        )
        self._tasks[task.id] = task
        return task

    def _persist(self, task: TaskRecord) -> None:
        if self._path is None:
            return
        with sqlite3.connect(self._path) as connection:
            connection.execute(
                """INSERT INTO async_tasks(id,user_id,status,created_at,result,error)
                VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                user_id=excluded.user_id,
                status=excluded.status, result=excluded.result, error=excluded.error""",
                (task.id, task.user_id, task.status, task.created_at.isoformat(),
                 json.dumps(
                     task.result.model_dump(mode="json")
                     if hasattr(task.result, "model_dump") else task.result,
                     ensure_ascii=False, default=str,
                 )
                 if task.result is not None else None, task.error),
            )

    def cleanup(self) -> None:
        if self._path is None:
            return
        cutoff = datetime.now() - timedelta(hours=self._retention_hours)
        with sqlite3.connect(self._path) as connection:
            connection.execute(
                "DELETE FROM async_tasks WHERE created_at < ?",
                (cutoff.isoformat(),),
            )

    async def run(self, task_id: str, operation: Callable[[], Awaitable[Any]]) -> None:
        task = self.get(task_id)
        if task is None:
            return
        task.status = "running"
        self._persist(task)
        try:
            task.result = await operation()
            task.status = "completed"
            self._persist(task)
        except Exception as exc:
            task.status = "failed"
            task.error = f"{type(exc).__name__}: {exc}"
            self._persist(task)


__all__ = ["TaskRecord", "TaskStore"]

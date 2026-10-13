"""异步任务状态表（存储层）。

它在这里，而不是原先的 `app/api/tasks.py`：任务状态的持久化是**存储关注点**，
与 HTTP 无关。放在 api 层曾带来两个具体问题：

- 组装根 `bootstrap` 必须 import api 包的内部模块，而 api 的依赖注入又要
  import 组装根，形成方向上的来回；
- 「存储后端」这个概念被拆到两处 —— `STORAGE_BACKEND=json` 时活动记录走
  JSON，任务状态却仍然写 SQLite，配置语义对不上。

`database_path=None` 时退化为纯内存存储，便于单元测试。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable
from uuid import uuid4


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
            if self._expired(task):
                # 过期任务即便还躺在缓存里也不能再返回。只删库是不够的：
                # get() 优先读内存，单进程部署下所有任务都在这里，
                # 那样保留期就形同虚设。
                self._tasks.pop(task_id, None)
                return None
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
        if self._expired(task):
            # 过期任务不入缓存，否则反复查询历史任务会把内存撑大
            return None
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
                (
                    task.id,
                    task.user_id,
                    task.status,
                    task.created_at.isoformat(),
                    json.dumps(
                        task.result.model_dump(mode="json")
                        if hasattr(task.result, "model_dump")
                        else task.result,
                        ensure_ascii=False,
                        default=str,
                    )
                    if task.result is not None
                    else None,
                    task.error,
                ),
            )

    def _expired(self, task: TaskRecord) -> bool:
        """是否已超出保留期。"""
        return task.created_at < datetime.now() - timedelta(hours=self._retention_hours)

    def cleanup(self) -> None:
        """按保留期清理过期任务。

        **内存缓存必须先清**：`get()` 优先读它，只删库的话过期任务照样
        查得到（单进程部署下所有任务都在缓存里，等于保留期不起作用），
        而且这个字典会只增不减。
        """
        cutoff = datetime.now() - timedelta(hours=self._retention_hours)
        for task_id, task in list(self._tasks.items()):
            if task.created_at < cutoff:
                del self._tasks[task_id]

        if self._path is None:
            return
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

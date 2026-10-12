"""单进程异步任务状态表。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable
from uuid import uuid4


@dataclass
class TaskRecord:
    id: str
    status: str = "queued"
    created_at: datetime = field(default_factory=datetime.now)
    result: Any = None
    error: str | None = None


class TaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, TaskRecord] = {}

    def create(self) -> TaskRecord:
        task = TaskRecord(id=uuid4().hex)
        self._tasks[task.id] = task
        return task

    def get(self, task_id: str) -> TaskRecord | None:
        return self._tasks.get(task_id)

    async def run(self, task_id: str, operation: Callable[[], Awaitable[Any]]) -> None:
        task = self.get(task_id)
        if task is None:
            return
        task.status = "running"
        try:
            task.result = await operation()
            task.status = "completed"
        except Exception as exc:
            task.status = "failed"
            task.error = f"{type(exc).__name__}: {exc}"


__all__ = ["TaskRecord", "TaskStore"]

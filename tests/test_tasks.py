"""异步任务状态表的测试。

重点是**保留期**：`cleanup()` 只删数据库是不够的，因为 `get()` 优先读内存
缓存，而单进程部署下所有任务都在缓存里——那样 `TASK_RETENTION_HOURS`
等于完全没生效，缓存还会只增不减。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from app.storage.tasks import TaskStore


def backdate(store: TaskStore, task_id: str, hours: float) -> None:
    """把任务及其数据库行的创建时间倒拨，用来模拟过期。

    刻意直接改缓存里的记录对象（与 store 内部是同一个引用），
    因为要验证的正是「缓存里的过期任务会不会被返回」。
    """
    when = datetime.now() - timedelta(hours=hours)
    store._tasks[task_id].created_at = when
    if store._path is not None:
        with sqlite3.connect(store._path) as connection:
            connection.execute(
                "UPDATE async_tasks SET created_at = ? WHERE id = ?",
                (when.isoformat(), task_id),
            )


class TestRetention:
    def test_expired_task_is_not_returned(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db", retention_hours=1)
        task = store.create()

        assert store.get(task.id) is not None
        backdate(store, task.id, hours=2)

        assert store.get(task.id) is None, "过期任务仍从缓存里被返回，保留期形同虚设"

    def test_cleanup_purges_memory_cache(self, tmp_path: Path) -> None:
        """回归：原来 cleanup() 只删库，内存字典只增不减。"""
        store = TaskStore(tmp_path / "t.db", retention_hours=1)
        old = store.create()
        fresh = store.create()
        backdate(store, old.id, hours=2)

        store.cleanup()

        assert old.id not in store._tasks
        assert fresh.id in store._tasks

    def test_cleanup_purges_database(self, tmp_path: Path) -> None:
        path = tmp_path / "t.db"
        store = TaskStore(path, retention_hours=1)
        old = store.create()
        fresh = store.create()
        backdate(store, old.id, hours=2)

        store.cleanup()

        with sqlite3.connect(path) as connection:
            rows = [row[0] for row in connection.execute("SELECT id FROM async_tasks")]
        assert rows == [fresh.id]

    def test_create_triggers_cleanup(self, tmp_path: Path) -> None:
        """没有后台清理线程，清理靠 create() 顺带触发，这条行为要守住。"""
        store = TaskStore(tmp_path / "t.db", retention_hours=1)
        old = store.create()
        backdate(store, old.id, hours=2)

        store.create()

        assert store.get(old.id) is None

    def test_expired_row_is_not_cached_when_loaded(self, tmp_path: Path) -> None:
        """从库里读到的过期任务不该被塞进缓存，否则反复查询会撑大内存。"""
        store = TaskStore(tmp_path / "t.db", retention_hours=1)
        task = store.create()
        backdate(store, task.id, hours=2)
        store._tasks.clear()  # 模拟进程重启：缓存为空，只剩库里的行

        assert store.get(task.id) is None
        assert task.id not in store._tasks

    def test_fresh_task_survives(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db", retention_hours=24)
        task = store.create()

        store.cleanup()

        assert store.get(task.id) is not None


class TestWithoutDatabase:
    """database_path=None 时退化为纯内存存储。"""

    def test_in_memory_only(self) -> None:
        store = TaskStore(None, retention_hours=1)
        task = store.create()

        assert store.get(task.id) is task
        backdate(store, task.id, hours=2)
        assert store.get(task.id) is None

    def test_cleanup_is_safe_without_database(self) -> None:
        store = TaskStore(None)
        store.create()
        store.cleanup()  # 不该抛


class TestUserScoping:
    def test_other_users_cannot_read(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db")
        task = store.create(user_id="owner")

        assert store.get(task.id, user_id="owner") is not None
        assert store.get(task.id, user_id="intruder") is None

    def test_scoping_applies_after_reload_from_database(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db")
        task = store.create(user_id="owner")
        store._tasks.clear()

        assert store.get(task.id, user_id="intruder") is None


class TestRun:
    async def test_records_completed_result(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db")
        task = store.create(user_id="u1")

        async def operation() -> dict[str, str]:
            return {"ok": "yes"}

        await store.run(task.id, operation)

        assert task.status == "completed"
        assert task.result == {"ok": "yes"}
        # 也要落库：换个进程来查应该还是 completed
        store._tasks.clear()
        reloaded = store.get(task.id)
        assert reloaded is not None
        assert reloaded.status == "completed"
        assert reloaded.result == {"ok": "yes"}

    async def test_records_failure(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db")
        task = store.create()

        async def boom() -> None:
            raise RuntimeError("流水线炸了")

        await store.run(task.id, boom)

        assert task.status == "failed"
        assert "流水线炸了" in (task.error or "")

    async def test_unknown_task_is_ignored(self, tmp_path: Path) -> None:
        store = TaskStore(tmp_path / "t.db")

        async def operation() -> None:
            raise AssertionError("任务不存在时不该执行操作")

        await store.run("不存在的任务", operation)  # 不该抛

    async def test_pydantic_result_is_serialized(self, tmp_path: Path) -> None:
        """结果可能是 pydantic 模型（就是 CampaignResponse），要能落库与还原。"""
        from app.models.assets import ImageAsset

        store = TaskStore(tmp_path / "t.db")
        task = store.create()

        async def operation() -> ImageAsset:
            return ImageAsset(status="demo", image_url="/generated/a.png")

        await store.run(task.id, operation)

        store._tasks.clear()
        reloaded = store.get(task.id)
        assert reloaded is not None
        assert reloaded.result["image_url"] == "/generated/a.png"

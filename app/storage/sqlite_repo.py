"""基于 SQLite 的活动仓储。

只使用标准库 sqlite3；记录主体仍保存为 JSON，保证与 API 契约一致。
首次初始化仅执行幂等建表，不迁移或删除既有 JSON 文件。

失败语义必须与 JSON 实现一致（见 `storage/base.py` 的契约）：
单条记录损坏时**跳过并记警告**，而不是抛异常让整个列表失败。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.errors import StorageError
from app.logging_setup import get_logger
from app.models.campaign import CampaignResponse, CampaignSummary
from app.storage.base import is_safe_campaign_id

logger = get_logger(__name__)


class SqliteCampaignRepository:
    def __init__(self, database_path: Path) -> None:
        self._path = Path(database_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS campaigns (
                        id TEXT PRIMARY KEY,
                        owner_id TEXT,
                        created_at TEXT NOT NULL,
                        product_name TEXT NOT NULL,
                        overall_score INTEGER,
                        payload TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_campaigns_created_at "
                    "ON campaigns(created_at DESC)"
                )
                columns = {row[1] for row in connection.execute("PRAGMA table_info(campaigns)")}
                if "owner_id" not in columns:
                    connection.execute("ALTER TABLE campaigns ADD COLUMN owner_id TEXT")
        except sqlite3.Error as exc:
            raise StorageError(f"初始化 SQLite 仓储失败：{exc}") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path)
        connection.row_factory = sqlite3.Row
        return connection

    def save(self, campaign: CampaignResponse) -> None:
        if not is_safe_campaign_id(campaign.id):
            raise StorageError(f"非法的记录 id：{campaign.id!r}")
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO campaigns
                        (id, owner_id, created_at, product_name, overall_score, payload)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        owner_id=excluded.owner_id,
                        created_at=excluded.created_at,
                        product_name=excluded.product_name,
                        overall_score=excluded.overall_score,
                        payload=excluded.payload
                    """,
                    (
                        campaign.id,
                        campaign.owner_id,
                        campaign.created_at.isoformat(),
                        campaign.request.product_name,
                        campaign.score.overall_score,
                        campaign.model_dump_json(),
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError(f"保存记录 {campaign.id} 失败：{exc}") from exc

    def get(self, campaign_id: str, owner_id: str | None = None) -> CampaignResponse | None:
        if not is_safe_campaign_id(campaign_id):
            return None
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT payload, owner_id FROM campaigns WHERE id = ?", (campaign_id,)
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(f"读取记录 {campaign_id} 失败：{exc}") from exc
        if row is None or (owner_id is not None and row["owner_id"] != owner_id):
            return None
        try:
            return CampaignResponse.model_validate_json(row["payload"])
        except ValueError as exc:
            # 与 JSON 实现保持一致：损坏即「按不存在处理」，只记警告。
            # 原来这里抛 StorageError，于是同一条坏数据在 json 后端下
            # 只是列表少一条，在 sqlite 后端下却是 404 变 500。
            logger.warning("记录 %s 格式不合法，按不存在处理：%s", campaign_id, exc)
            return None

    def list(self, limit: int = 50, owner_id: str | None = None) -> list[CampaignSummary]:
        if limit <= 0:
            return []
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    """
                    SELECT id, created_at, product_name, overall_score, payload
                    FROM campaigns
                    WHERE (? IS NULL OR owner_id = ?)
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (owner_id, owner_id, limit),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(f"读取历史记录失败：{exc}") from exc

        summaries: list[CampaignSummary] = []
        for row in rows:
            try:
                record = CampaignResponse.model_validate_json(row["payload"])
            except ValueError as exc:
                # 与 JSON 实现保持一致：跳过坏记录并记警告。
                # 一条坏数据不该让整个历史页打不开（见 storage/base.py 契约）。
                logger.warning("历史记录 %s 格式不合法，已跳过：%s", row["id"], exc)
                continue
            summaries.append(record.to_summary())
        return summaries


__all__ = ["SqliteCampaignRepository"]

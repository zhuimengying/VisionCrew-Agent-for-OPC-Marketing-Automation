"""基于 SQLite 的活动仓储。

只使用标准库 sqlite3；记录主体仍保存为 JSON，保证与 API 契约一致。
首次初始化仅执行幂等建表，不迁移或删除既有 JSON 文件。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.errors import StorageError
from app.models.campaign import CampaignResponse, CampaignSummary
from app.storage.json_repo import _SAFE_ID_RE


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
        except sqlite3.Error as exc:
            raise StorageError(f"初始化 SQLite 仓储失败：{exc}") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path)
        connection.row_factory = sqlite3.Row
        return connection

    def save(self, campaign: CampaignResponse) -> None:
        if not _SAFE_ID_RE.match(campaign.id or ""):
            raise StorageError(f"非法的记录 id：{campaign.id!r}")
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO campaigns
                        (id, created_at, product_name, overall_score, payload)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        created_at=excluded.created_at,
                        product_name=excluded.product_name,
                        overall_score=excluded.overall_score,
                        payload=excluded.payload
                    """,
                    (
                        campaign.id,
                        campaign.created_at.isoformat(),
                        campaign.request.product_name,
                        campaign.score.overall_score,
                        campaign.model_dump_json(),
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError(f"保存记录 {campaign.id} 失败：{exc}") from exc

    def get(self, campaign_id: str) -> CampaignResponse | None:
        if not _SAFE_ID_RE.match(campaign_id or ""):
            return None
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT payload FROM campaigns WHERE id = ?", (campaign_id,)
                ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(f"读取记录 {campaign_id} 失败：{exc}") from exc
        if row is None:
            return None
        try:
            return CampaignResponse.model_validate_json(row["payload"])
        except ValueError as exc:
            raise StorageError(f"记录 {campaign_id} 格式不合法：{exc}") from exc

    def list(self, limit: int = 50) -> list[CampaignSummary]:
        if limit <= 0:
            return []
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    """
                    SELECT id, created_at, product_name, overall_score, payload
                    FROM campaigns
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(f"读取历史记录失败：{exc}") from exc

        summaries: list[CampaignSummary] = []
        for row in rows:
            try:
                record = CampaignResponse.model_validate_json(row["payload"])
                summaries.append(record.to_summary())
            except ValueError as exc:
                raise StorageError(f"历史记录 {row['id']} 格式不合法：{exc}") from exc
        return summaries


__all__ = ["SqliteCampaignRepository"]

"""持久化抽象。

用 Protocol 而不是基类，是为了让 V1.0 换 SQLite 时只需要新增一个
`SqliteCampaignRepository` 并实现同样三个方法，业务代码零改动。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.models.campaign import CampaignResponse, CampaignSummary


@runtime_checkable
class CampaignRepository(Protocol):
    """生成记录的仓储。"""

    def save(self, campaign: CampaignResponse) -> None:
        """写入一条记录。失败抛 StorageError。"""
        ...

    def get(self, campaign_id: str, owner_id: str | None = None) -> CampaignResponse | None:
        """按 id 读取；不存在或 id 非法时返回 None。"""
        ...

    def list(self, limit: int = 50, owner_id: str | None = None) -> list[CampaignSummary]:
        """按创建时间**倒序**返回摘要列表。

        注意是「按时间」而不是「按文件名」——文件名是随机 UUID，
        对它排序等于随机排序。
        """
        ...


__all__ = ["CampaignRepository"]

"""持久化抽象。

用 Protocol 而不是基类，是为了让 V1.0 换 SQLite 时只需要新增一个
`SqliteCampaignRepository` 并实现同样三个方法，业务代码零改动。

**两个实现的行为必须一致，尤其是失败时。** 这条不是洁癖：json 实现原本
「跳过损坏记录」，sqlite 实现原本「抛 StorageError」，于是同一份历史数据
换个后端就从「少显示一条」变成「整个历史页 500」。契约写在下面方法的
文档里，`tests/test_storage.py::TestSharedContract` 对两个实现跑同一组
用例，防止它们再次悄悄跑偏。
"""

from __future__ import annotations

import re
from typing import Protocol, runtime_checkable

from app.models.campaign import CampaignResponse, CampaignSummary

#: 只允许 uuid4().hex 或标准 UUID 形式。
#: `campaign_id` 来自 URL，直接拼路径会形成目录穿越（`../../` 可读到项目外
#: 任意文件）。这是两个实现**共享**的安全约束，所以放在协议旁边，
#: 而不是让 sqlite 实现去 import json 实现的私有符号。
_SAFE_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$"
)


def is_safe_campaign_id(value: str | None) -> bool:
    """id 是否形如 uuid4().hex 或标准 UUID。"""
    return bool(_SAFE_ID_RE.match(value or ""))


@runtime_checkable
class CampaignRepository(Protocol):
    """生成记录的仓储。"""

    def save(self, campaign: CampaignResponse) -> None:
        """写入一条记录。

        id 非法或写入失败时抛 `StorageError`。
        """
        ...

    def get(self, campaign_id: str, owner_id: str | None = None) -> CampaignResponse | None:
        """按 id 读取。

        不存在、id 非法、以及**记录本身损坏**，一律返回 None
        （损坏的情况会记一条警告，便于运维发现）。
        """
        ...

    def list(self, limit: int = 50, owner_id: str | None = None) -> list[CampaignSummary]:
        """按创建时间**倒序**返回摘要列表。

        单条记录损坏时**跳过它并记警告**，而不是让整个列表失败——
        一条坏数据不该让历史页整体打不开。

        注意是「按时间」而不是「按文件名」——文件名是随机 UUID，
        对它排序等于随机排序。
        """
        ...


__all__ = ["CampaignRepository", "is_safe_campaign_id"]

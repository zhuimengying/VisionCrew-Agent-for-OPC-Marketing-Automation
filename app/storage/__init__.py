"""存储层：结果持久化。

这里放三类持久化，它们彼此独立但同属一层：

- `base.py`       —— `CampaignRepository` 协议 + 共享的 id 校验
- `json_repo.py`  —— 活动记录的 JSON 实现
- `sqlite_repo.py`—— 活动记录的 SQLite 实现
- `tasks.py`      —— 异步任务状态表
"""

from app.storage.base import CampaignRepository, is_safe_campaign_id
from app.storage.json_repo import JsonCampaignRepository
from app.storage.tasks import TaskRecord, TaskStore

__all__ = [
    "CampaignRepository",
    "JsonCampaignRepository",
    "TaskRecord",
    "TaskStore",
    "is_safe_campaign_id",
]

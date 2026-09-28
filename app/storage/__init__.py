"""存储层：结果持久化。"""

from app.storage.base import CampaignRepository
from app.storage.json_repo import JsonCampaignRepository

__all__ = ["CampaignRepository", "JsonCampaignRepository"]

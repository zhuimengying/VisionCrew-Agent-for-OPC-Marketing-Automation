"""基于本地 JSON 文件的仓储实现。

三条健壮性设计：

1. **原子写入**：先写 `.tmp` 再 `os.replace`。直接覆写时若进程中断，
   会留下一个半截的 JSON，之后读取必然失败。
2. **容错读取**：遇到损坏文件只记警告并跳过，不让一条坏记录
   导致整个历史列表 500。
3. **路径校验**：`campaign_id` 来自 URL，直接拼路径会形成目录穿越
   （`../../` 可读到项目外任意文件）。这里只接受十六进制/UUID 形状的 id。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from app.errors import StorageError
from app.logging_setup import get_logger
from app.models.campaign import CampaignResponse, CampaignSummary

logger = get_logger(__name__)

#: 只允许 uuid4().hex 或标准 UUID 形式，杜绝目录穿越
_SAFE_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$")


class JsonCampaignRepository:
    """把每次生成结果存成 `data/<id>.json`。"""

    def __init__(self, data_dir: Path) -> None:
        self._dir = Path(data_dir)

    # ------------------------------------------------------------------
    def save(self, campaign: CampaignResponse) -> None:
        path = self._path_for(campaign.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f"{path.name}.tmp")
        try:
            temp.write_text(campaign.model_dump_json(indent=2), encoding="utf-8")
            os.replace(temp, path)
        except OSError as exc:
            raise StorageError(f"保存记录 {campaign.id} 失败：{exc}") from exc
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:  # pragma: no cover - 清理失败不影响主流程
                    logger.warning("残留临时文件未能删除：%s", temp)

    def get(self, campaign_id: str, owner_id: str | None = None) -> CampaignResponse | None:
        if not _SAFE_ID_RE.match(campaign_id or ""):
            return None
        record = self._load(self._dir / f"{campaign_id}.json")
        if record is None or (owner_id is not None and record.owner_id != owner_id):
            return None
        return record

    def list(self, limit: int = 50, owner_id: str | None = None) -> list[CampaignSummary]:
        if not self._dir.is_dir():
            return []

        summaries: list[CampaignSummary] = []
        for path in self._dir.glob("*.json"):
            record = self._load(path)
            if record is not None and (owner_id is None or record.owner_id == owner_id):
                summaries.append(record.to_summary())

        # 按创建时间倒序。原实现是 sorted(glob, reverse=True)，
        # 而文件名是随机 UUID，等于随机排序，历史列表的时间顺序是错的。
        summaries.sort(key=lambda item: item.created_at, reverse=True)
        if limit > 0:
            summaries = summaries[:limit]
        return summaries

    # ------------------------------------------------------------------
    def _path_for(self, campaign_id: str) -> Path:
        if not _SAFE_ID_RE.match(campaign_id or ""):
            raise StorageError(f"非法的记录 id：{campaign_id!r}")
        return self._dir / f"{campaign_id}.json"

    def _load(self, path: Path) -> CampaignResponse | None:
        try:
            return CampaignResponse.model_validate_json(path.read_text(encoding="utf-8"))
        except OSError as exc:
            logger.warning("读取记录失败，已跳过 %s：%s", path.name, exc)
        except ValueError as exc:
            # 损坏或结构不兼容的历史文件：跳过而不是让整个接口失败
            logger.warning("记录格式不合法，已跳过 %s：%s", path.name, exc)
        return None


__all__ = ["JsonCampaignRepository"]

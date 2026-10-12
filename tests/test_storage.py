"""仓储实现的测试：原子写入、容错读取、时间排序、路径校验。"""

from __future__ import annotations

import json
import shutil
from uuid import uuid4
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.errors import StorageError
from app.models.assets import PlatformAsset
from app.models.campaign import CampaignRequest, CampaignResponse
from app.storage.json_repo import JsonCampaignRepository
from app.storage.sqlite_repo import SqliteCampaignRepository

_ID_OLD = "11111111-1111-1111-1111-111111111111"
_ID_NEW = "22222222-2222-2222-2222-222222222222"


def _record(campaign_id: str, created_at: datetime, product: str = "测试咖啡杯") -> CampaignResponse:
    return CampaignResponse(
        id=campaign_id,
        created_at=created_at,
        request=CampaignRequest(
            product_name=product,
            product_info="一款用于测试的保温咖啡杯产品信息。",
            target_audience="城市白领",
        ),
    )


@pytest.fixture
def repo(work_dir: Path) -> JsonCampaignRepository:
    return JsonCampaignRepository(work_dir / "data")


class TestSaveAndGet:
    def test_roundtrip(self, repo: JsonCampaignRepository) -> None:
        repo.save(_record(_ID_OLD, datetime(2026, 1, 1)))
        loaded = repo.get(_ID_OLD)
        assert loaded is not None
        assert loaded.id == _ID_OLD
        assert loaded.request.product_name == "测试咖啡杯"

    def test_get_missing_returns_none(self, repo: JsonCampaignRepository) -> None:
        assert repo.get(_ID_NEW) is None

    @pytest.mark.parametrize(
        "bad_id",
        ["", "not-a-uuid", "../../../etc/passwd", "..\\..\\windows\\system32", "a" * 10],
    )
    def test_rejects_unsafe_ids_on_read(self, repo: JsonCampaignRepository, bad_id: str) -> None:
        """回归：id 直接拼路径会形成目录穿越。"""
        assert repo.get(bad_id) is None

    def test_rejects_unsafe_ids_on_write(self, repo: JsonCampaignRepository) -> None:
        with pytest.raises(StorageError):
            repo.save(_record("../../evil", datetime(2026, 1, 1)))

    def test_no_temp_file_left_behind(self, repo: JsonCampaignRepository, work_dir: Path) -> None:
        repo.save(_record(_ID_OLD, datetime(2026, 1, 1)))
        assert list((work_dir / "data").glob("*.tmp")) == []


class TestList:
    def test_sorted_by_created_at_desc(self, repo: JsonCampaignRepository) -> None:
        """回归测试。

        原实现是 `sorted(glob('*.json'), reverse=True)`，按随机 UUID 文件名排序，
        等于随机顺序，历史列表的时间序是错的。
        """
        now = datetime(2026, 6, 1, 12, 0, 0)
        repo.save(_record(_ID_OLD, now - timedelta(days=2), product="较旧的产品"))
        repo.save(_record(_ID_NEW, now, product="最新的产品"))

        items = repo.list()
        assert [item.product_name for item in items] == ["最新的产品", "较旧的产品"]

    def test_skips_corrupt_file(self, repo: JsonCampaignRepository, work_dir: Path) -> None:
        """一条坏记录不应该让整个历史接口失败。"""
        repo.save(_record(_ID_OLD, datetime(2026, 1, 1)))
        (work_dir / "data" / "broken.json").write_text("{ 这不是合法 JSON", encoding="utf-8")

        items = repo.list()
        assert len(items) == 1
        assert items[0].id == _ID_OLD

    def test_respects_limit(self, repo: JsonCampaignRepository) -> None:
        base = datetime(2026, 1, 1)
        repo.save(_record(_ID_OLD, base))
        repo.save(_record(_ID_NEW, base + timedelta(hours=1)))
        assert len(repo.list(limit=1)) == 1
        assert repo.list(limit=1)[0].id == _ID_NEW

    def test_missing_directory_returns_empty(self, work_dir: Path) -> None:
        repo = JsonCampaignRepository(work_dir / "not-created-yet")
        assert repo.list() == []


class TestSerializedFormat:
    """落盘格式必须与接口返回的字段名一致。"""

    @staticmethod
    def _record_with_asset(campaign_id: str, created_at: datetime) -> CampaignResponse:
        record = _record(campaign_id, created_at)
        record.final_assets = {
            "小红书": PlatformAsset(
                platform="小红书",
                size="1024x1536",
                copy_text="测试文案",
            )
        }
        return record

    def test_persisted_keys_match_wire_names(
        self,
        repo: JsonCampaignRepository,
        work_dir: Path,
    ) -> None:
        """回归测试。

        pydantic 的 `model_dump_json()` 默认 by_alias=False，而 FastAPI 序列化
        响应时用 by_alias=True。若不显式统一，同一个模型会产出两种格式：
        文件里是 `copy_text`、接口里是 `copy`。

        `data/` 下的记录是后续论文实验的数据来源，格式与接口不一致会让人
        写出基于错误字段名的分析脚本。
        """
        repo.save(self._record_with_asset(_ID_OLD, datetime(2026, 1, 1)))

        payload = json.loads(
            (work_dir / "data" / f"{_ID_OLD}.json").read_text(encoding="utf-8")
        )
        asset = payload["final_assets"]["小红书"]

        assert "copy" in asset
        assert "copy_text" not in asset

    def test_legacy_files_using_field_name_still_load(
        self,
        repo: JsonCampaignRepository,
        work_dir: Path,
    ) -> None:
        """兼容性：早期落盘用字段名 `copy_text`，必须仍能读出。"""
        path = work_dir / "data" / f"{_ID_OLD}.json"
        path.parent.mkdir(parents=True, exist_ok=True)

        payload = json.loads(
            self._record_with_asset(_ID_OLD, datetime(2026, 1, 1)).model_dump_json(
                by_alias=True
            )
        )
        node = payload["final_assets"]["小红书"]
        node["copy_text"] = node.pop("copy")
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        loaded = repo.get(_ID_OLD)
        assert loaded is not None
        assert loaded.final_assets["小红书"].copy_text == "测试文案"


class TestSqliteRepository:
    @pytest.fixture
    def repo(self, work_dir: Path) -> SqliteCampaignRepository:
        database_path = work_dir / "data" / f"visioncrew-{uuid4().hex}.db"
        return SqliteCampaignRepository(database_path)

    def test_roundtrip_and_list(self, repo: SqliteCampaignRepository) -> None:
        repo.save(_record(_ID_OLD, datetime(2026, 1, 1), product="较旧产品"))
        repo.save(_record(_ID_NEW, datetime(2026, 1, 2), product="最新产品"))

        loaded = repo.get(_ID_NEW)
        assert loaded is not None
        assert loaded.request.product_name == "最新产品"
        assert [item.id for item in repo.list()] == [_ID_NEW, _ID_OLD]

    def test_upsert_keeps_one_record(self, repo: SqliteCampaignRepository) -> None:
        # 使用独立实例，避免不同测试运行器对类内 fixture 的缓存策略影响断言。
        repo = SqliteCampaignRepository(repo._path.with_name(f"upsert-{uuid4().hex}.db"))
        repo.save(_record(_ID_OLD, datetime(2026, 1, 1), product="旧名称"))
        repo.save(_record(_ID_OLD, datetime(2026, 1, 2), product="新名称"))

        assert len(repo.list()) == 1
        assert repo.get(_ID_OLD).request.product_name == "新名称"

    def test_rejects_unsafe_ids(self, repo: SqliteCampaignRepository) -> None:
        assert repo.get("../../outside") is None
        with pytest.raises(StorageError):
            repo.save(_record("../../outside", datetime(2026, 1, 1)))

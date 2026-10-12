import pytest

from app.config import Settings


def test_rejects_invalid_optimization_threshold() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, optimization_score_threshold=101)


def test_rejects_invalid_task_retention() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, task_retention_hours=0)

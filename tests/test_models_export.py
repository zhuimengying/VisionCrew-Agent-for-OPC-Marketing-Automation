"""`app.models` 统一出口的防腐烂测试。

这个文件曾经漏掉 `vision` 与 `brand` 两个模块的模型，于是
`from app.models import BrandConsistency` 直接 ImportError，而模块本身
看起来一切正常。这类「出口清单」最容易在新增模块时被忘掉，所以用
**自动发现**来断言，而不是手写一份名单。
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

import app.models as models_package

MODELS_DIR = Path(models_package.__file__).parent


def _modules() -> list[str]:
    return sorted(
        path.stem
        for path in MODELS_DIR.glob("*.py")
        if path.stem != "__init__"
    )


def _public_classes(module_name: str) -> list[str]:
    """收集模块里**自己定义**的公开类（不含 import 进来的）。"""
    source = (MODELS_DIR / f"{module_name}.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            names.append(node.name)
    return names


def test_every_model_module_is_discovered() -> None:
    """至少要有几个模块，避免自动发现写错导致「全部通过」的假绿。"""
    modules = _modules()
    assert "campaign" in modules
    assert "vision" in modules
    assert "brand" in modules
    assert len(modules) >= 5


@pytest.mark.parametrize("module_name", _modules())
def test_module_public_classes_are_reexported(module_name: str) -> None:
    """每个模型模块里定义的公开类都必须在统一出口里。"""
    expected = _public_classes(module_name)
    missing = [name for name in expected if name not in models_package.__all__]
    assert missing == [], (
        f"app/models/{module_name}.py 里的 {missing} 没有出现在 "
        f"app/models/__init__.py 的 __all__ 中"
    )


@pytest.mark.parametrize("module_name", _modules())
def test_module_public_classes_are_importable_from_package(module_name: str) -> None:
    """不仅要列在 __all__，还要真的能从 app.models 导入。"""
    for name in _public_classes(module_name):
        module = importlib.import_module(f"app.models.{module_name}")
        assert getattr(module, name) is getattr(models_package, name)


def test_all_entries_resolve() -> None:
    """__all__ 里不能有拼错或已删除的名字。"""
    broken = [name for name in models_package.__all__ if not hasattr(models_package, name)]
    assert broken == []


def test_all_has_no_duplicates() -> None:
    assert len(models_package.__all__) == len(set(models_package.__all__))

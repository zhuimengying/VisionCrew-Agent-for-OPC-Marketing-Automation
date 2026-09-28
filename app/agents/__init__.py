"""Agent 层。

五个 Agent 各占一个文件，彼此之间**没有任何 import 关系**：
它们只依赖 `base`（协议与降级逻辑）、`prompts`（提示词格式）和 `models`（输出契约）。

这就是并行开发的边界约定——两个人同时改 `visual.py` 和 `reviewer.py`
不会产生任何合并冲突。
"""

from app.agents.base import AgentOutcome, BaseAgent
from app.agents.copywriter import CopywriterAgent
from app.agents.optimizer import OptimizerAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.strategy import StrategyAgent
from app.agents.visual import VisualAgent

__all__ = [
    "AgentOutcome",
    "BaseAgent",
    "CopywriterAgent",
    "OptimizerAgent",
    "ReviewerAgent",
    "StrategyAgent",
    "VisualAgent",
]

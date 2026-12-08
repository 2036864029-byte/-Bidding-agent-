"""
Agent 可插拔骨架 — 基于 LangGraph StateGraph 的招投标智能助手。

本包**只**提供图构建原语与 single 图：``build_graph``。不依赖 ``orchestration``。

对外入口（2026-12-08 断环后变更）：
    from orchestration import AgentGraph       # 新入口（应用级门面，含 single↔supervisor 分发）
    from orchestration.app import AgentGraph   # 等价写法

    agent = AgentGraph()
    result = agent.invoke("招标方式有哪些？")

⚠️ ``from agent import AgentGraph`` 已**移除**：``AgentGraph`` 需同时知道 single 与
supervisor 两张图，属组合根职责，已迁至 ``orchestration.app``（详见
docs/execution_plans/break_agent_orchestration_cycle_plan_20261208.md）。
此处刻意保留一条**显式 ImportError**，避免有人为了"兼容"把反向依赖加回来。

CLI 入口：
    python -m agent --question "招标方式有哪些？"
    python -m agent --interactive
"""

from __future__ import annotations

__all__: list[str] = []


def __getattr__(name: str):
    """旧入口的显式报错（**不要**改成惰性转发 —— 那只是把反向依赖藏进函数里）。"""
    if name == "AgentGraph":
        raise ImportError(
            "AgentGraph 已移至 orchestration（2026-12-08 断开 agent→orchestration 反向依赖）。"
            "请改用：from orchestration import AgentGraph。"
            "原因见 docs/execution_plans/break_agent_orchestration_cycle_plan_20261208.md"
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

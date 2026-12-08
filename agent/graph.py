"""
Graph — StateGraph 构建与编译。

核心骨架层，负责：
  - 构建 StateGraph("agent") 主流程
  - 实现 _with_fallback 全局异常兜底
  - 注册所有业务节点和条件边
  - 注入 Checkpointer 并编译
  - 只负责 single 图；AgentGraph 门面（single↔supervisor 分发）见 orchestration.app
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph

from core.config.settings import Settings as PublicKBSettings
from core.errors.fallback import accepts_config, with_fallback
from core.llm.registry import create_llm_for_slot

from .checkpointer import create_checkpointer
from .nodes.base import get_node_spec
from .registry import CapabilityRegistry, get_default_registry
from .router import build_router_node
from .state import AgentState

logger = logging.getLogger(__name__)

# ═════════════════════════════════════════════════════════
# 全局异常兜底包装器（W2-1：实现已下沉 core.errors.fallback）
# ═════════════════════════════════════════════════════════
# 兼容别名保留：既有测试与调用方仍可 `from agent.graph import _with_fallback`。
# 语义见 core/errors/fallback.py —— 任何未捕获异常 → 友好降级 + 分支耗时指标。
_with_fallback = with_fallback
_accepts_config = accepts_config


# ═════════════════════════════════════════════════════════
# 路由条件函数
# ═════════════════════════════════════════════════════════

def _route_by_intent(state: AgentState) -> str:
    """条件边路由：直接返回 router_intent 枚举值。"""
    return state.get("router_intent", "fallback")


def _clarify_next(state: AgentState) -> str:
    """clarify 出边：续跑拿到答复 → 回路由重新判定；取消/同步终态 → 结束。

    挂起期间（`interrupt()`）本边不会被求值 —— 图在节点内暂停，checkpoint 落盘。
    """
    br = state.get("business_result") or {}
    data = br.get("data") if isinstance(br.get("data"), dict) else {}
    if data.get("resolved") and data.get("answer"):
        return "router"
    return "end"


# ═════════════════════════════════════════════════════════
# 图构建
# ═════════════════════════════════════════════════════════

def build_graph(
    *,
    llm: Optional[BaseChatModel] = None,
    checkpointer: Optional[BaseCheckpointSaver] = None,
    registry: Optional[CapabilityRegistry] = None,
) -> Any:
    """构建并编译 StateGraph。

    Args:
        llm: 对话模型实例。若为 None 则自动从配置创建。
        checkpointer: 检查点存储器。若为 None 则使用 MemorySaver。
        registry: 能力注册表（默认进程级）。节点与条件边按 registry 的 enabled
            能力动态注册；新增能力登记即接线，本文件零改动（解 R9）。

    Returns:
        编译后的 CompiledStateGraph，可直接 invoke。
    """
    if llm is None:
        # 默认走 models.yaml 的 router 槽位（temperature=0，与现状 create_llm 等价）
        llm = create_llm_for_slot("router", PublicKBSettings())
        logger.info("LLM 初始化: slot=router model=%s",
                     getattr(llm, "model_name", getattr(llm, "model", "?")))

    if checkpointer is None:
        checkpointer = create_checkpointer("memory")

    reg = registry or get_default_registry()
    specs = reg.enabled_specs()
    if not specs:
        raise ValueError("registry 无可路由能力（enabled_specs 为空）")

    # ── 创建图 ──
    graph = StateGraph(AgentState)

    # ── 注册节点 ──
    # Router（不需要 _with_fallback，自身有异常处理）；W3-4 内容安全前置挂在入口：
    # 命中（超长/有害请求）→ 短路返回安全回复；未命中 → 照常路由。
    from .guardrails.output import with_output_guardrails
    from .nodes.safety import SAFETY_BLOCKED_ROUTE, with_safety_gate

    router_node = build_router_node(llm, registry=reg)
    graph.add_node("router", with_safety_gate(router_node))

    # 业务节点 — 按 registry enabled 能力动态注册；fallback 本身已是兜底不包装
    # W3-4：`with_output_guardrails` 外包 `_with_fallback` —— 异常兜底后再做
    # 输出形状校验（必填/answer 非空/data 契约），失败降级但保留诊断。
    path_map: Dict[str, str] = {}
    wired_nodes: set[str] = set()
    for spec in specs:
        node_name = spec.graph_node
        if node_name in wired_nodes:
            path_map[spec.id] = node_name
            continue
        ns = get_node_spec(node_name)
        if ns is None:
            raise ValueError(
                f"capability {spec.id!r} 引用的节点 {node_name!r} 未登记 NodeSpec，"
                "请在 agent.nodes.base 中 register 该节点 entry"
            )
        entry = ns.entry if node_name == "fallback" else with_output_guardrails(_with_fallback(ns.entry))
        graph.add_node(node_name, entry)
        wired_nodes.add(node_name)
        path_map[spec.id] = node_name
        logger.info("动态注册节点: %s (capability=%s)", node_name, spec.id)

    # ── 澄清终态节点（Phase 3）：追问无法消解 → 反问 + 一键候选（替代硬拒答）
    from .nodes.clarify import node_clarify

    graph.add_node("clarify", with_output_guardrails(_with_fallback(node_clarify)))

    # ── 边 ──
    # Phase 2（2026-09-16）：understand_merged=true 时改写并入 router 一次结构化调用
    # （入口直连 router）；false 保留独立 rewrite 节点（W3-1 + Phase 1 触发放宽，回退用）。
    if PublicKBSettings().understand_merged:
        graph.set_entry_point("router")
    else:
        from .nodes.rewrite import build_rewrite_node

        graph.add_node("rewrite", build_rewrite_node())
        graph.set_entry_point("rewrite")
        graph.add_edge("rewrite", "router")

    # router → 条件边分发到业务节点（map 由 registry 生成）
    # W3-4：安全闸门短路时 router_intent=SAFETY_BLOCKED_ROUTE → 直接 END。
    # Phase 3：router_intent=clarify → 澄清终态节点。
    graph.add_conditional_edges(
        "router", _route_by_intent,
        {**path_map, SAFETY_BLOCKED_ROUTE: END, "clarify": "clarify"},
    )

    # 所有业务节点 → END（直接终止，无中间 format_output 层）
    for node_name in wired_nodes:
        graph.add_edge(node_name, END)
    # Phase 3 / P5：clarify 续跑拿到答复 → 回路由（中断续跑）；否则终态结束。
    graph.add_conditional_edges(
        "clarify", _clarify_next, {"router": "router", "end": END},
    )

    # ── 编译 ──
    compiled = graph.compile(checkpointer=checkpointer)
    logger.info("StateGraph 编译完成，checkpointer=%s，capabilities=%s",
                type(checkpointer).__name__, list(spec.id for spec in specs))

    return compiled

"""应用级图门面：single ↔ supervisor 模式分发（2026-12-08 断环，原 agent/graph.py:188-386）。

为什么放在 orchestration/ 而不是 agent/：
    本模块是**组合根** —— 它需要同时知道 single 图（``agent.graph.build_graph``）
    与 supervisor 图（``orchestration.main_graph.build_supervisor_graph``）。
    agent 是内层，不应反向知道 orchestration；组合根放在允许知道两边的编排层。

依赖方向（不可回退，守卫见 tests/core/test_dependency_direction.py）：
    core ← public_kb ← agent ← orchestration ← api

对外入口：
    from orchestration.app import AgentGraph      # 新（推荐）
    from orchestration import AgentGraph          # 同上（包级 re-export）
    from agent import AgentGraph                  # ❌ 已移除：会抛 ImportError 并指向本模块

行为契约（与搬移前逐字一致，勿"顺手优化"）：
    - ``AgentGraph()`` 不传 mode 时读 ``AGENT_MODE``，**缺省 supervisor**；
    - 未知取值 → warning 后回退 supervisor；
    - ``mode="single"`` 是回滚路径，行为与 single 图完全一致。
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent.checkpointer import create_checkpointer
from agent.graph import build_graph
from agent.registry import CapabilityRegistry
from agent.state import AgentState

logger = logging.getLogger(__name__)


def _interrupt_payload(interrupts: Sequence[Any]) -> Optional[Dict[str, Any]]:
    """把 LangGraph 的 Interrupt 摊平成可 JSON 化的载荷（取首个）。

    形如 ``{"id": "...", "type": "clarification", "question": "...", "candidates": [...]}``。

    （2026-12-08 随 ``AgentGraph`` 一并搬入：仅 ``AgentGraph.invoke`` 使用。）
    """
    for item in interrupts or []:
        value = getattr(item, "value", item)
        if isinstance(value, dict):
            return {"id": getattr(item, "id", None), **value}
        return {"id": getattr(item, "id", None), "value": value}
    return None


# ═════════════════════════════════════════════════════════
# 模式分发（P6 / G-4）：single 单图 ↔ supervisor 多 Agent
# ═════════════════════════════════════════════════════════

def build_agent_graph(
    *,
    mode: str = "single",
    llm: Optional[BaseChatModel] = None,
    checkpointer: Optional[BaseCheckpointSaver] = None,
    registry: Optional[CapabilityRegistry] = None,
) -> Any:
    """按模式构建主图。

    - "single"（默认）：单图（router → 业务节点）。
    - "supervisor"：多 Agent 主图（orchestration/，三级路由 + handoff）。

    二者共享 llm/checkpointer/registry 装配面；AGENT_MODE 环境变量可在外层切换。
    """
    if mode == "supervisor":
        from orchestration.main_graph import build_supervisor_graph  # 延迟：避免循环

        return build_supervisor_graph(
            llm=llm, checkpointer=checkpointer, registry=registry,
        )
    return build_graph(llm=llm, checkpointer=checkpointer, registry=registry)


# ═════════════════════════════════════════════════════════
# AgentGraph — 对外统一入口
# ═════════════════════════════════════════════════════════

class AgentGraph:
    """招投标智能助手 Agent 对外入口。

    Usage:
        agent = AgentGraph()
        result = agent.invoke("招标方式有哪些？")
        print(result["answer"])
    """

    def __init__(
        self,
        *,
        llm: Optional[BaseChatModel] = None,
        checkpointer_backend: str = "memory",
        checkpointer_conn: Optional[str] = None,
        registry: Optional[CapabilityRegistry] = None,
        mode: Optional[str] = None,
    ) -> None:
        """初始化 Agent。

        Args:
            llm: 对话模型。None 则自动创建 ChatOpenAI(deepseek-chat)。
            checkpointer_backend: 记忆后端，可选 "memory" | "sqlite" | "postgres" | "redis"
            checkpointer_conn: 后端连接串。postgres **必填**（C6）；
                sqlite 留空则取 `Settings.checkpointer_sqlite_path`。
            registry: 能力注册表（默认进程级默认注册表）。
            mode: 主图模式 "single" | "supervisor"。None 时读环境变量 AGENT_MODE
                （9.3 Track C 起默认 supervisor = 多 Agent 主图 orchestration/；
                single 为回滚路径）。
        """
        if mode is None:
            mode = os.getenv("AGENT_MODE", "supervisor").lower()
        if mode not in ("single", "supervisor"):
            logger.warning("未知 AGENT_MODE=%r，回退 supervisor", mode)
            mode = "supervisor"
        self._mode = mode
        self._llm = llm
        self._registry = registry
        self._checkpointer = create_checkpointer(
            checkpointer_backend, connection_string=checkpointer_conn,
        )
        self._graph = build_agent_graph(
            mode=mode, llm=self._llm, checkpointer=self._checkpointer,
            registry=self._registry,
        )
        logger.info("AgentGraph 就绪（mode=%s）", mode)

    def invoke(
        self,
        question: str,
        thread_id: str = "default",
        *,
        context_docs: Optional[Sequence[Tuple[str, str]]] = None,
    ) -> Dict[str, Any]:
        """单次问答。

        Args:
            question: 用户问题
            thread_id: 会话线程 ID（用于多轮对话记忆隔离）
            context_docs: 可选 (文件名, 清洗后 markdown) 列表，作为文档上下文
                经 SystemMessage 注入（D-0-2，doc_qa 消费；AgentState 不加字段）。

        Returns:
            {"answer": str, "intent": str, "business_result": dict}
        """
        logger.info("用户提问: %s", question[:100])

        messages = self._build_input_messages(question, context_docs)
        result = self._graph.invoke(
            {"messages": messages},
            config={"configurable": {"thread_id": thread_id}},
        )
        return self._to_public_result(result)

    def resume(self, thread_id: str = "default", value: Any = None) -> Dict[str, Any]:
        """从**中断处续跑**（HITL）：把用户答复写回挂起的 `interrupt()`。

        前提：上一轮 `invoke` 返回 `interrupted=True`（clarify 挂起），且
        checkpointer 后端可持久化（memory 仅在进程内有效）。`value` 为答复载荷
        （字符串 / {"answer": ...} / {"candidate": ...}）。

        Returns:
            与 `invoke` 同构（可能再次 interrupted）。
        """
        from langgraph.types import Command

        logger.info("续跑 session=%s value=%r", thread_id, str(value)[:60])
        result = self._graph.invoke(
            Command(resume=value),
            config={"configurable": {"thread_id": thread_id}},
        )
        return self._to_public_result(result)

    @staticmethod
    def _to_public_result(result: Dict[str, Any]) -> Dict[str, Any]:
        """图输出 → 对外契约（answer / intent / business_result / 中断信息）。"""
        interrupts = result.get("__interrupt__") or []
        messages = result.get("messages", [])
        answer = str(messages[-1].content) if messages else ""

        return {
            "answer": answer,
            "intent": result.get("router_intent", "unknown"),
            "business_result": result.get("business_result", {}),
            "interrupted": bool(interrupts),
            "interrupt": _interrupt_payload(interrupts),
        }

    def stream(
        self,
        question: str,
        thread_id: str = "default",
        *,
        context_docs: Optional[Sequence[Tuple[str, str]]] = None,
    ):
        """流式问答（生成器；context_docs 同 invoke）。"""
        logger.info("流式提问: %s", question[:100])

        messages = self._build_input_messages(question, context_docs)
        for event in self._graph.stream(
            {"messages": messages},
            config={"configurable": {"thread_id": thread_id}},
        ):
            yield event

    @staticmethod
    def _build_input_messages(
        question: str,
        context_docs: Optional[Sequence[Tuple[str, str]]] = None,
    ) -> List[Any]:
        """构造图输入消息：文档上下文以 SystemMessage 前缀注入（D-0-2）。

        条目为 ``(文件名, markdown)`` 或 ``(文件名, markdown, kind)``；kind 取
        ``"explicit"``（客户端显式传 file_ids，默认）| ``"session"``（服务端按会话
        自动附着）。前缀不同 → 路由层优先级不同（见 agent/nodes/doc_qa.py）。
        """
        messages: List[Any] = []
        if context_docs:
            from agent.nodes.doc_qa import DOC_CONTEXT_MARKER, SESSION_DOC_MARKER

            parts, session_ctx = [], False
            for entry in context_docs:
                name, content = entry[0], entry[1]
                if len(entry) > 2 and entry[2] == "session":
                    session_ctx = True
                parts.append(f"[文件：{name}]\n{content}")
            marker = SESSION_DOC_MARKER if session_ctx else DOC_CONTEXT_MARKER
            messages.append(
                SystemMessage(content=f"{marker}\n" + "\n\n".join(parts))
            )
        messages.append(HumanMessage(content=question))
        return messages

    def get_state(self, thread_id: str = "default") -> Optional[AgentState]:
        """获取指定会话的当前状态。"""
        config = {"configurable": {"thread_id": thread_id}}
        state = self._graph.get_state(config)
        return state.values if state else None

    def delete_thread(self, thread_id: str) -> bool:
        """删除某会话的检查点（W2-4 会话过期清理用）。

        Returns:
            是否真正删除（后端不支持时 False，不抛错）。
        """
        from .checkpointer import delete_thread as _delete_thread

        return _delete_thread(self._checkpointer, thread_id)

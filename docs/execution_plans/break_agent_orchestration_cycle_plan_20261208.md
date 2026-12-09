# 断环执行计划：`agent ↔ orchestration` 反向依赖

- **制定日期**：2026-12-08
- **前置**：PR #1（`refactor/repo-structure`，P0→P3 结构治理）**已合并到 main 且 main 绿**
- **工时**：**2–3 小时**，一次性提交（不适合拆 commit）
- **风险**：低-中。失败方式是 `ImportError`（启动即炸），**不是静默降级**
- **影响范围**：纯搬移，**零功能变更**；改 1 个新文件 + 1 个文件瘦身 + 15 处导入点 + 3 处守卫/文档

---

## 1. 目标与非目标

### 目标

| # | 目标 | 判据 |
|---|---|---|
| G1 | 删除 `agent → orchestration` 反向边 | `import agent, agent.graph` 后 `orchestration` **不在** `sys.modules` |
| G2 | 依赖图变成可断言的链 | `core ← public_kb ← agent ← orchestration ← api` |
| G3 | 用测试固化方向，防回潮 | 新增 `tests/core/test_dependency_direction.py`（矩阵 + 窄例外） |
| G4 | 行为逐字不变 | `AgentGraph()` 默认仍是 `supervisor`；`AGENT_MODE=single` 仍回滚到单图 |

### 非目标（本计划**不做**）

- ❌ 不动 `core → public_kb`（`core/jobs/cpu_pool.py` 的进程池 worker）：那是"包装放错抽屉"，
  唯一调用方是 api 上传路径，本计划**只把它登记为窄例外**，不动代码（理由见 §8.2）
  —— *后续已在 PR #3 清理，见 §8.2 末尾与 §13.5*
- ❌ 不改 `agent → api`（`agent/__main__.py` 的 `python -m agent` 薄转发），同样登记为窄例外
- ❌ 不做 packaging / `src/`（那是 P4，独立排期）
- ❌ 不重命名 `orchestration` 包、不改任何业务逻辑、prompt、召回链

---

## 2. 为什么这条边要动（现状证据）

### 2.1 正向依赖是对的

`orchestration/` 顶层就 import `agent.*`，方向正确（supervisor 图是用 agent 的节点与 registry 拼的）：

| 位置 | 内容 |
|---|---|
| `orchestration/supervisor.py:32` | `from agent.registry import ...` |
| `orchestration/main_graph.py:28-29` | `from agent.registry import ...` / `from agent.state import AgentState` |
| `orchestration/registry_wiring.py:17-18` | `from agent.nodes.base import ...` / `from agent.registry import ...` |

### 2.2 反向边只有一个位置，且它是"组合根"

`agent/graph.py:192-212`：

```python
def build_agent_graph(*, mode="single", ...):
    if mode == "supervisor":
        from orchestration.main_graph import build_supervisor_graph  # 延迟：避免循环
        return build_supervisor_graph(...)
    return build_graph(...)
```

而 `AgentGraph.__init__`（`graph.py:249-250`）：

```python
if mode is None:
    mode = os.getenv("AGENT_MODE", "supervisor").lower()   # 缺省 = supervisor
```

**结论**：`agent/graph.py` 里装的是一个**知道两个孩子（single / supervisor）的工厂 + 对外门面**，
属于**组合根（composition root）**职责。所谓"循环"是**位置问题**，不是语义上的双向依赖。

### 2.3 三个关键事实（决定改法）

1. **`build_agent_graph` 没有任何外部调用者**（全仓仅 `agent/graph.py:260` 一处内部调用）
   → 它不需要保持公开，可以整体搬走。
2. **`os` 在 `agent/graph.py` 只被第 250 行使用**（`AGENT_MODE`）→ 搬走后 `import os`（第 15 行）
   变成未使用 → **ruff 阻断集（F401）会红** → 必须删除该 import。
3. **不能改 `tests/core/test_legacy_path_allowlist.py` 来防回潮**：它第 74 行断言
   `len(_SHELL_FILES) >= len(REMOVED_SHELLS)`，两者当前都是 18；加了 `REMOVED_SHELLS` 条目
   却不加 `_SHELL_FILES`（没有对应文件可列）→ **这个断言会失败**。
   → 改用 §8.3 的运行时金丝雀。

---

## 3. 方案选型（为什么"搬家"而不是"注入"）

| 方案 | 反向边 | 功能影响 | 失败方式 | 判定 |
|---|---|---|---|---|
| **A. 搬组合根到 `orchestration/`** | ✅ 消失 | **零**（类体/默认值/校验逻辑原样搬） | 漏改导入点 → `ImportError`，启动即炸 | ✅ **采用** |
| B. 注入 `supervisor_builder` 参数 | ✅ 消失 | **高**：`AgentGraph()` 默认会掉到 single | **静默降级**（无 supervisor 三级路由与 handoff，回答变差不报错） | ❌ 否决 |
| C. 注册表自注册（orchestration 导入时回填 agent） | ✅ 消失 | 中：依赖"orchestration 已被 import"的隐式前提 | 视实现，可能静默 | ❌ 否决 |
| D. 只加守卫，声明例外 | ❌ 保留 | 零 | 无 | ❌ 与 G1 冲突 |

**为什么否决 B（这是本计划最关键的判断）**：本仓库 `AgentGraph()` 的默认模式是
`supervisor`（`AGENT_MODE` 缺省值）。注入方案若把 builder 默认设为 `None`，**任何一处调用点
漏传参数就会悄悄退化成 single 图** —— 路由直接走业务节点、没有三级路由与 handoff，
线上表现为"回答质量下降但不报错"。这正是本仓库最忌讳的 `_with_fallback` 类静默降级。
搬家方案漏改的地方是 `ImportError`，**启动即失败**，不会带病上线。

---

## 4. 前置检查（动手前 5 分钟）

```powershell
git checkout main
git pull
# ① main 必须是绿的（PR #1 已合并后的基线）
.venv/Scripts/python.exe scripts/ci/local_ci.py
# ② 确认反向边还在（预期会输出 1 条 graph.py:207）
git grep -n "from orchestration" -- "agent/*.py" "agent/**/*.py"
# ③ 记录当前 import 站点清单（后面逐条勾）
git grep -n "AgentGraph" -- "*.py" | Where-Object { $_ -match "import|from" }

git checkout -b refactor/break-agent-orchestration-cycle
```

---

## 5. 改动清单

### 5.1 搬移边界（精确到行）

`agent/graph.py` 共 386 行，切分如下：

| 区间 | 内容 | 去向 |
|---|---|---|
| 1–33 | 模块 docstring + imports | 保留（**删 `import os`**） |
| 35–41 | `_with_fallback` / `_accepts_config` 兼容别名 | 保留 |
| 44–186 | `_route_by_intent` / `_clarify_next` / `_interrupt_payload` / `build_graph` | 保留 |
| **188–212** | **`build_agent_graph`（模式分发）** | → `orchestration/app.py` |
| **215–386** | **`class AgentGraph`**（`__init__` / `invoke` / `resume` / `stream` / `get_state` / `delete_thread` / `_to_public_result` / `_build_input_messages`） | → `orchestration/app.py` |

搬移后 `agent/graph.py` ≈ 186 行，**只负责** single 图构建。

### 5.2 新文件 `orchestration/app.py`

```python
"""应用级图门面：single ↔ supervisor 模式分发（2026-12-08 断环）。

为什么放在 orchestration/ 而不是 agent/：
    本模块是**组合根**——它需要同时知道 single 图（agent.graph.build_graph）与
    supervisor 图（orchestration.main_graph.build_supervisor_graph）。
    agent 是内层，不该反向知道 orchestration；组合根放在允许知道两边的编排层。

依赖方向（不可回退，守卫见 tests/core/test_dependency_direction.py）：
    core ← public_kb ← agent ← orchestration ← api

对外入口：
    from orchestration.app import AgentGraph      # 新（推荐）
    from orchestration import AgentGraph          # 同上（包级 re-export）
    from agent import AgentGraph                  # ❌ 已移除，会抛 ImportError 并指向本模块
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent.checkpointer import create_checkpointer
from agent.graph import build_graph
from agent.registry import CapabilityRegistry

logger = logging.getLogger(__name__)


def build_agent_graph(*, mode="single", llm=None, checkpointer=None, registry=None):
    """按模式构建主图（原 agent/graph.py:192-212，逻辑逐字搬移）。"""
    if mode == "supervisor":
        # 保留函数内延迟 import：单图调用方不必拉起 supervisor 子图模块
        from orchestration.main_graph import build_supervisor_graph
        return build_supervisor_graph(llm=llm, checkpointer=checkpointer, registry=registry)
    return build_graph(llm=llm, checkpointer=checkpointer, registry=registry)


class AgentGraph:
    """（原 agent/graph.py:215-386 整体搬移，方法体一字不改）"""
    ...
```

> **搬移原则：只搬不改。** 类体、`AGENT_MODE` 的读取与未知值回退、
> `create_checkpointer` 调用、`_to_public_result` 的字段映射 —— 全部原样，
> 唯一允许的差异是 docstring 补充归属说明。

### 5.3 `agent/graph.py` 的 import 清理（否则 lint 红）

搬走 `os` 的唯一使用者后，第 15 行 `import os` 变成 F401。删除它。

其余 import **全部保留**（已逐个核实仍有使用）：

| 符号 | 搬移后仍需？ | 依据 |
|---|---|---|
| `create_checkpointer` | ✅ 需要 | `build_graph` 第 106 行也用 |
| `BaseCheckpointSaver` / `BaseChatModel` / `CapabilityRegistry` | ✅ | `build_graph` 签名（84–86 行） |
| `get_default_registry` / `get_node_spec` / `build_router_node` | ✅ | `build_graph` 内部（108/135/122 行） |
| `os` | ❌ **删除** | 仅 250 行（已搬走） |

### 5.4 `orchestration/__init__.py` 导出

在现有 import 块加入，并在 `__all__` 追加两项：

```python
from .app import AgentGraph, build_agent_graph

__all__ = [..., "AgentGraph", "build_agent_graph"]
```

> 注意 `orchestration/__init__.py` 已经顶层 import `.main_graph` / `.supervisor` / `.registry_wiring`，
> 后者会拉起 `agent.*`；`app.py` 再 import `agent.graph` 不产生新环（`agent` 已不再 import `orchestration`）。

### 5.5 `agent/__init__.py`：删 re-export + 显式报错

**必须真删**，否则等于没改（边原封不动）。为让老路径失败得**响亮且可诊断**，用 `__getattr__` 抛 `ImportError`：

```python
"""...（docstring 里的 `from agent import AgentGraph` 示例改为 `from orchestration import AgentGraph`）"""

def __getattr__(name: str):
    if name == "AgentGraph":
        raise ImportError(
            "AgentGraph 已移至 orchestration.app（2026-12-08 断开 agent→orchestration 反向依赖）。"
            "请改用：from orchestration import AgentGraph  "
            "（原因见 docs/execution_plans/break_agent_orchestration_cycle_plan_20261208.md）"
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__: list[str] = []
```

> ❌ **不要**用惰性转发（`__getattr__` 里 `import orchestration`）——那只是把边藏进函数里，
> 静态守卫看不见，等于自欺。

### 5.6 15 处导入点（逐条，改完用 §6.4 复核）

| # | 文件:行 | 原 | 新 |
|---|---|---|---|
| 1 | `api/cli.py:25` | `from agent import AgentGraph` | `from orchestration.app import AgentGraph` |
| 2 | `api/deps.py:18` | `from agent import AgentGraph` | 同上 |
| 3 | `api/server.py:31` | `from agent import AgentGraph, doc_context` | `from orchestration.app import AgentGraph` + `from agent import doc_context` |
| 4 | `evals/runners/agent_trace.py:185` | `from agent import AgentGraph`（**函数内**） | `from orchestration.app import AgentGraph` |
| 5 | `evals/runners/system.py:31` | `from agent import AgentGraph`（函数内） | 同上 |
| 6 | `scripts/run_agent_live_smoke.py:175` | 同上 | 同上 |
| 7 | `scripts/run_knowledge_citation_eval.py:295` | 同上 | 同上 |
| 8 | `scripts/run_multiturn_eval.py:76` | 同上 | 同上 |
| 9 | `scripts/run_three_core_evaluation.py:51` | 同上 | 同上 |
| 10 | `scripts/smoke_test.py:11` | 同上 | 同上 |
| 11 | `scripts/archive/run_evaluation.py:87` | 同上 | 同上（冻结归档，但 import 会炸，必须改） |
| 12 | `tests/agent/test_clarify_interrupt.py:21` | `from agent.graph import AgentGraph` | `from orchestration.app import AgentGraph` |
| 13 | `tests/agent/test_doc_qa_node.py:8` | `from agent import AgentGraph` | `from orchestration.app import AgentGraph` |
| 14 | `tests/e2e_chain_verify.py:79` | `from agent.graph import AgentGraph`（函数内） | 同上 |
| 15 | `tests/e2e_chain_verify.py:100` | 同上 | 同上 |

> 第 4/5/6–11/14/15 是**函数内 import**，最容易漏 —— 逐条勾完再跑测试。

### 5.7 文档同步

| 文件 | 改什么 |
|---|---|
| `agent/__init__.py` docstring | `from agent import AgentGraph` → `from orchestration import AgentGraph` |
| `AGENTS.md` / `CLAUDE.md` | 若有 `from agent import AgentGraph` 示例，同步（当前无则跳过） |
| `tests/core/test_legacy_path_allowlist.py` | **不改**（见 §2.3 第 3 点） |
| `docs/project_overview.md` §3.2 | 补一句"`AgentGraph` 门面位于 `orchestration/app.py`" |

---

## 6. 执行步骤与四道验证

### 6.1 执行顺序（严格按此序，每步都可回退）

```powershell
# 1) 建新文件：把 agent/graph.py:188-386 剪切进 orchestration/app.py（补 docstring + imports）
# 2) 瘦身 agent/graph.py：删 188-386、删第 15 行 import os
# 3) 改 orchestration/__init__.py：导出 AgentGraph / build_agent_graph
# 4) 改 agent/__init__.py：删 re-export，加 __getattr__ 报错
# 5) 改 15 处导入点（§5.6）
# 6) 跑四道验证（§6.2-6.5），全绿再继续
# 7) 加守卫（§8）
# 8) 一次性提交
```

### 6.2 验证 ①：边真的断了（机器证据，不靠肉眼）

```powershell
# 期望：False —— import agent + agent.graph 不会拉起 orchestration
.venv/Scripts/python.exe -c "import sys, agent, agent.graph; print('orchestration' in sys.modules)"

# 期望：只剩 n（orchestration 本身），agent 不再有反向 import
.venv/Scripts/python.exe -c "import sys, agent.graph; print([m for m in sys.modules if m.startswith('orchestration')])"
```

### 6.3 验证 ②：默认行为不变（双模式）

```powershell
# 期望：supervisor（与改动前一致）
.venv/Scripts/python.exe -c "import orchestration; print(orchestration.AgentGraph()._mode)"

# 期望：single（AGENT_MODE 回滚路径仍有效）
$env:AGENT_MODE='single'; .venv/Scripts/python.exe -c "import orchestration; print(orchestration.AgentGraph()._mode)"; Remove-Item Env:AGENT_MODE

# 期望：新入口与旧入口一致（旧入口已在 ④ 验证报错）
.venv/Scripts/python.exe -c "from orchestration import AgentGraph as A; from orchestration.app import AgentGraph as B; print(A is B)"
```

### 6.4 验证 ③：全门禁 + 收集期（importlib 模式下改导入路径最易在此暴露）

```powershell
.venv/Scripts/python.exe scripts/ci/local_ci.py
# 期望：lint / test / contract / frontend 四道全绿
```

补一条 CI 调用方式（R2：console script 与 `python -m` 不等价）：

```powershell
.venv/Scripts/pytest.exe tests/agent tests/core -q
```

### 6.5 验证 ④：老入口失败得响亮

```powershell
# 期望：ImportError，且消息里出现 "orchestration"
.venv/Scripts/python.exe -c "from agent import AgentGraph"
# 期望：CLI 链路装配正常（不真跑问答）
.venv/Scripts/python.exe -c "import api.cli, api.deps; print('ok')"
# 期望：python -m agent 仍可用
.venv/Scripts/python.exe -m agent --question "招标方式有哪些？"
```

> 最后一条需要真实 LLM/MySQL；不可用时改用 `scripts/run_agent_live_smoke.py`
> 或只验证 `--help` 路径。

---

## 7. 守卫与防回潮（3 件）

### 7.1 新增 `tests/core/test_dependency_direction.py`：包级依赖矩阵

**取边的方式**：对每个包的 `*.py` 做 AST 扫描，取 `Import`/`ImportFrom` 的顶层包名
（与 `tests/core/test_dependency_isolation.py` 同一手法，复用其 `_imported_modules` 思路）。

**矩阵（本 PR 之后的期望值）**：

```python
ALLOWED_EDGES = {
    "core":          set(),                                     # 平台层：零业务依赖
    "public_kb":     {"core"},
    "price_engine":  {"core"},
    "agent":         {"core", "public_kb", "price_engine"},     # ← 本 PR 删掉 orchestration
    "orchestration": {"core", "agent"},
    "channels":      {"core"},
    "api":           {"core", "agent", "channels", "price_engine", "orchestration"},
    "evals":         {"core", "agent", "public_kb"},
}

#: 允许的窄例外：只放行「某个文件 → 某个包」，不整包放行
#: 这样以后谁在 core/config 里偷偷 import public_kb，守卫照样红。
#: ⚠️ PR #3 之后 (core/jobs/cpu_pool.py, public_kb) 已移除，仅剩入口薄转发一条。
NARROW_EXCEPTIONS = {
    ("agent/__main__.py", "api"),             # `python -m agent` 薄转发入口
}
```

**断言**：

```python
def test_no_unexpected_package_edges():
    # 扫出的边 - 矩阵允许的边 - 窄例外 = 必须为空
    ...

def test_agent_does_not_import_orchestration():
    # 显式断言本 PR 的成果，防止回退（比矩阵断言更易读、失败信息更直白）
    ...
```

**实现注意**：矩阵要与"实际扫描结果"核对一次再落地 —— 先跑扫描打印真实边集，
逐条确认后在矩阵里表达（不要凭记忆写）。

### 7.2 运行时金丝雀：老入口必须报错

放进同一个测试文件（**替代**改 `test_legacy_path_allowlist.py`，因为后者有
`len(_SHELL_FILES) >= len(REMOVED_SHELLS)` 的不变量，见 §2.3）：

```python
def test_agent_package_does_not_reexport_agent_graph():
    """旧入口 `from agent import AgentGraph` 必须显式失败 —— 防止为了兼容又加回 re-export。"""
    import importlib
    agent_pkg = importlib.import_module("agent")
    with pytest.raises(ImportError, match="orchestration"):
        agent_pkg.AgentGraph
```

### 7.3 文档

`orchestration/app.py` 的 docstring 写清"为什么组合根放这里 + 依赖方向不可回退"，
`agent/graph.py` 顶部 docstring 补一句"本模块只负责 single 图；supervisor 分发见
`orchestration.app`"。

---

## 8. 两条**不在本计划处理**的边（登记为窄例外，说明理由）

### 8.1 `agent → api`

唯一位置 `agent/__main__.py:18`（`from api.cli import main`），是 `python -m agent`
的薄转发入口。它不构成真实设计耦合（`api` 依赖 `agent` 是主方向，这个只是入口 shim）。
**登记窄例外**，不搬。

### 8.2 `core → public_kb`

唯一位置 `core/jobs/cpu_pool.py:87`，在**必须可 pickle 的顶层 worker** 里：

```python
def parse_file_worker(data: bytes, name: str) -> dict:   # 父进程提交，子进程执行
    from public_kb.ingestion.parse_tool import parse_file
```

- 它**不是** RAG 私有步骤：`public_kb/ingestion/parse_tool.py` 是**共享工具**
  （docstring 明写"供 doc_qa 对临时文件做单次问答"，并导出 `parse_file_as_tool()`）。
- 这个 worker 的存在原因是**API 异步上传不让同步解析阻塞提问**（commit `3615a49`），
  唯一调用方是 `api/server.py:86`。
- **不要用"协议注入"去修**：注册表由父进程填充，Windows spawn 的子进程是全新解释器，
  注册表为空 → 上传解析**静默失败**（Linux fork 能跑，属跨平台差异坑）。
- 若将来要修，正确做法是**搬这 15 行包装**到 `api/`（其唯一调用方所在层），
  `parse_tool` 一行不动。**本计划只登记窄例外，不动代码。**

> ✅ **2026-12-08 后续已清理**（PR #3，分支 `refactor/break-core-public-kb-edge`）：
> `parse_file_worker` 迁至 `api/upload_worker.py`，`core/jobs/cpu_pool.py` 只保留通用池，
> `core` 的包级依赖**归零**（`ALLOWED_EDGES["core"] = set()` 且无窄例外）。
> `api` 相应新增允许边 `→ public_kb`（上传解析走共享解析工具，方向正确）。
> 详见 §13.5。

---

## 9. 风险登记

| 风险 | 触发方式 | 后果 | 缓解 |
|---|---|---|---|
| **R1 兼容诱惑** | 为"不破坏 `from agent import AgentGraph`"而保留 re-export | 边原封不动，白改 | §7.2 金丝雀 + review 时检查 `agent/__init__.py` 无 `graph` import |
| **R2 漏改导入点** | 15 处中有 9 处是**函数内 import**，测试/脚本只在特定分支触发 | 运行到那条路径才炸 | §5.6 逐条勾 + `git grep -n "AgentGraph"` 复核 + 全量门禁 |
| **R3 F401 lint** | 忘删 `agent/graph.py:15 import os` | lint 门禁红 | §5.3 已列明 |
| **R4 收集期失败** | `--import-mode=importlib` 下测试文件内 import 路径错误 | pytest 收集期报错 | §6.4 跑 `pytest.exe` + `python -m pytest` 两种 |
| **R5 双模式回归** | 只验 supervisor，漏验 `AGENT_MODE=single` | 回滚路径失效，线上切不回去 | §6.3 两个模式都验 |
| **R6 归档脚本** | `scripts/archive/run_evaluation.py` 属冻结区，容易"反正不用"而漏改 | 该脚本永久不可运行 | §5.6 第 11 条明确要求改 |

**不存在但值得说明的两点**：

- 不会产生新环：`orchestration/__init__` → `.app` → `agent.graph`（不再回头）。
- `AGENT_MODE` 语义更合理：应用级开关归编排层，`agent` 保持纯图构建。

---

## 10. 回滚

单一 commit，`git revert <sha>` 即整体回退（本改动不适合拆 commit，也不存在"只回退一半"的合理状态）。
**不要**用 `git revert --no-commit` 后手工挑拣 —— 搬移+导入点是原子改动。

---

## 11. 完成标准（DoD）

- [ ] `import agent, agent.graph` 后 `orchestration` 不在 `sys.modules`
- [ ] `from agent import AgentGraph` 抛 `ImportError`，消息指向 `orchestration.app`
- [ ] `orchestration.AgentGraph()._mode == "supervisor"`；`AGENT_MODE=single` 时为 `"single"`
- [ ] 15 处导入点全部改为 `orchestration.app`（`git grep -n "AgentGraph"` 无 `from agent` 残留）
- [ ] `local_ci.py` 四道全绿；`pytest.exe` 调用同样通过
- [ ] `tests/core/test_dependency_direction.py` 上线且绿（矩阵 + 窄例外 + 金丝雀）
- [ ] 提交信息写明"为什么是搬家不是注入"（防止后人以为是顺手重构）

---

## 12. 本计划之后还剩什么

| 项 | 说明 |
|---|---|
| ~~`core → public_kb` 的窄例外清理~~ | ✅ **已完成（PR #3）**：worker 迁至 `api/upload_worker.py`，core 依赖归零（见 §13.5） |
| P4-1 packaging（`[build-system]`） | 独立排期，收益是"任意 CWD 可 import"+mypy 全量 |
| P4-2 `src/` 收口 | 收益最低、代价最高，建议长期搁置 |
| `DATA/` 真改名 | 需一次停机窗口，三处同改（见结构治理计划 §7.3）|

---

## 13. 执行记录（2026-12-08，分支 `refactor/break-agent-orchestration-cycle`）

**已按本计划执行完毕**，基线 `6e7a50c`（PR #1 合并后的 main，backend 门禁绿）。

| commit | 内容 |
|---|---|
| `ecafac9` | 本计划文档 |
| 见下一条 | 断环实现 + 守卫（一次性提交，符合 §10） |

### 13.1 四道验证结果

| 验证 | 命令 | 结果 |
|---|---|---|
| ① 边已断 | `import agent, agent.graph` 后检查 `sys.modules` | **False**（`orchestration` 未被拉起）✅ |
| ② 行为不变 | `AgentGraph()._mode` / `AGENT_MODE=single` / 包级与模块级同类 | `supervisor` / `single` / `True` ✅ |
| ③ 全门禁 | `local_ci.py lint test contract` + `pytest.exe` | 全绿（lint 1.5s / test 215s / contract 19s），`pytest.exe` exit 0 ✅ |
| ④ 旧入口 | `from agent import AgentGraph` / `import api.*` / `python -m agent --help` | ImportError（消息指向 orchestration）/ ok / 正常 ✅ |

### 13.2 计划外的三个发现（均已处理）

1. **`_interrupt_payload` 必须一并搬**：它不是 import 来的符号，而是同模块函数（`graph.py:63`），
   本计划的 import 分析**覆盖不到它**；实际只有 `AgentGraph.invoke` 用它。
   处理：随类一起搬进 `orchestration/app.py`；搬后 `agent/graph.py` 的 `Sequence` import 也随之失效（已删）。
2. **E501 棘轮 +1（133→134）**：根因是 **ruff 的 E501 按显示宽度算，CJK 字符算 2 列**
   （我新增的一行 91 个 `len()` 字符 = 104 列）。已断行修掉，棘轮回到基线 133，**未刷基线**。
3. **守卫自身有一个静默漏洞（变异测试暴露）**：初版 `except SyntaxError: return []` 会让
   **带 BOM / 语法错误的文件在扫描中彻底隐形** —— 用 PowerShell `Set-Content -Encoding utf8`
   写的违规文件就这样被漏报。已改为 `utf-8-sig` 读取 + 解析失败**响亮抛错**，
   并用带 BOM 的违规文件复验通过。

### 13.3 守卫落地情况

`tests/core/test_dependency_direction.py`（4 项，全绿）：

- `test_package_dependencies_follow_allowed_edges`：矩阵按**实测边集**填写（未凭记忆），
  `agent` 的允许边已剔除 `orchestration`
- `test_agent_does_not_import_orchestration`：显式锚定断环成果
- `test_agent_package_does_not_reexport_agent_graph`：防"为兼容加回 re-export"
- `test_orchestration_exposes_agent_graph`：确保替代入口真的可用

**变异测试**（手动，未入库）：往 `agent/` 放一个 `from orchestration import AgentGraph`
的文件 → 守卫立刻报出 `agent → orchestration`；删除后恢复绿。⇒ 守卫不是空转。

**未采用的方案**：计划 §7.1 原打算把 `agent.graph.AgentGraph` 登记进
`test_legacy_path_allowlist.py`，实际会撞它 `len(_SHELL_FILES) >= len(REMOVED_SHELLS)`
的不变量（18 vs 18），故改用上面的运行时金丝雀（计划 §2.3 已预判）。

### 13.4 断环后边集（PR #2 的状态；`core → public_kb` 当时仍是窄例外）

```
core           -> public_kb（仅 core/jobs/cpu_pool.py，窄例外）
public_kb      -> core
price_engine   -> core
agent          -> core, public_kb, price_engine, api（仅 __main__.py，窄例外）
orchestration  -> core, agent
channels       -> core
api            -> core, agent, channels, orchestration, price_engine
evals          -> core, agent, orchestration, public_kb
```

### 13.5 后续清理：`core → public_kb` 归零（2026-12-08，PR #3）

本计划 §8.2 把该边登记为窄例外、不动代码。随后单独一个 PR 清理完毕：

| 项 | 处理 |
|---|---|
| `core/jobs/cpu_pool.py` | 删除 `parse_file_worker`（15 行）与 `__all__` 条目；docstring 改为"通用进程池，不承载具体业务 worker" |
| 新增 `api/upload_worker.py` | worker 迁入（唯一调用方所在层）；`parse_file` 仍在函数体内惰性导入 |
| `api/server.py::_parse_upload` | 改为 `from api.upload_worker import parse_file_worker` + `from core.jobs.cpu_pool import run_cpu_task` |
| 守卫矩阵 | `ALLOWED_EDGES["core"] = set()`（**无例外**）；`api` 新增 `→ public_kb`；删除 `(core/jobs/cpu_pool.py, public_kb)` 窄例外 |
| 保留的窄例外 | 仅 `agent/__main__.py → api`（`python -m agent` 薄转发） |

**验证补充（本计划未列，因当时未定是否动手）**：

- `import core.jobs.cpu_pool` 后 `public_kb` **不在** `sys.modules`
- worker 可 pickle 往返（`pickle.loads(pickle.dumps(f)) is f`）
- **真实子进程执行**（Windows spawn，`CPU_POOL_ENABLED=true`）：
  `run_cpu_task(parse_file_worker, b"...", "a.txt")` 成功，耗时 1.0s
  —— 这是本次搬迁最担心的点（spawn 会重新 import 模块），实测无问题
- `tests/api/test_upload_endpoint.py` + `test_concurrency_config.py` 通过
- `local_ci lint/test/contract` 全绿（2.8s / 227s / 18s）

**最终边集**：

```
core           -> （无）          ← 彻底归零
public_kb      -> core
price_engine   -> core
agent          -> core, public_kb, price_engine
orchestration  -> core, agent
channels       -> core
api            -> core, agent, channels, orchestration, price_engine, public_kb
evals          -> core, agent, orchestration, public_kb
```
仅剩一处窄例外：`agent/__main__.py → api`（入口薄转发，非设计耦合）。



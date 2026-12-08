"""包级依赖方向守卫（2026-12-08 断环：agent↔orchestration、core→public_kb）。

背景
----
1. `agent/graph.py` 曾为了 single↔supervisor 模式分发而反向 import `orchestration`，
   形成**真实的双向依赖**。2026-12-08 把组合根（`build_agent_graph` + `AgentGraph`）
   搬到 `orchestration/app.py`，反向边删除。
2. `core/jobs/cpu_pool.py` 曾把上传解析 worker（`parse_file_worker`）放在平台层，
   函数体内 import `public_kb.ingestion.parse_tool` → `core → public_kb` 反向依赖。
   2026-12-08 把该 worker 迁到 `api/upload_worker.py`（唯一调用方所在层），core 归零。

本文件把"依赖方向"从文档约定变成**会红的测试**（与 `test_legacy_path_allowlist.py`、
`test_no_reverse_dep.py` 同一套路）。

期望的依赖方向（单向，不可回退）::

    core ← public_kb ← agent ← orchestration ← api
      ↑        ↑                     ↑            │
      └ price_engine ────────────────┘            │
    （api 另可直连 public_kb：上传解析的进程池适配器在 api/upload_worker.py）

判据
----
1. 扫描 8 个包的 `*.py`，收集顶层包之间的 import 边（含函数内 import —— 那已经
   造成过事故，所以不能只看模块级）。
2. 边必须落在 `ALLOWED_EDGES` 内；`NARROW_EXCEPTIONS` 只放行**某个文件 → 某个包**，
   不整包放行（否则以后谁在任何地方偷偷 import 都查不出来）。
3. 两条显式断言：`agent` 不得 import `orchestration`；`agent.AgentGraph` 必须已移除。
"""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

#: 被守护的包（运行时 + 评测）
PACKAGES = (
    "core",
    "public_kb",
    "price_engine",
    "agent",
    "orchestration",
    "channels",
    "api",
    "evals",
)

#: 允许的包级依赖边（source -> 允许的目标包集合）。
#: 新增边必须改这里并说明理由 —— 这就是本守卫的"显式决策点"。
ALLOWED_EDGES: dict[str, set[str]] = {
    "core": set(),  # 平台层：零业务依赖（2026-12-08 起彻底为零，无例外）
    "public_kb": {"core"},
    "price_engine": {"core"},
    # 2026-12-08：从 agent 的允许边里删掉 orchestration（断环成果，勿加回）
    "agent": {"core", "public_kb", "price_engine"},
    "orchestration": {"core", "agent"},
    "channels": {"core"},
    # api 直连 public_kb：上传解析走共享解析工具（适配器在 api/upload_worker.py）
    "api": {"core", "agent", "channels", "orchestration", "price_engine", "public_kb"},
    "evals": {"core", "agent", "orchestration", "public_kb"},
}

#: 窄例外：只放行「某个文件 → 某个包」。整包放行会失去守卫意义。
NARROW_EXCEPTIONS: dict[tuple[str, str], str] = {
    ("agent/__main__.py", "api"): "`python -m agent` 的薄转发入口（CLI 实现在 api.cli）",
}


def _imported_package_heads(path: Path) -> list[tuple[str, int]]:
    """返回 [(顶层包名, 行号)]，只看绝对 import。

    ⚠️ 解析失败**必须响亮失败**，不能 `return []`：那会让一个带 BOM / 语法错误的文件
    在守卫里彻底隐形 —— 实测（2026-12-08）用 PowerShell `Set-Content -Encoding utf8`
    写出的文件带 BOM，`ast.parse` 抛 SyntaxError，守卫因此漏报了一条真实违规。
    """
    source = path.read_text(encoding="utf-8-sig")  # utf-8-sig 容忍 BOM
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:  # 语法错误由别的用例负责，但这里不能装作没看见
        raise AssertionError(f"依赖扫描无法解析 {path}: {exc}") from exc
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods = [node.module]
        else:
            continue
        for mod in mods:
            out.append((mod.split(".")[0], node.lineno))
    return out


def _collect_edges() -> list[tuple[str, str, str, int]]:
    """扫描出所有 (source_pkg, target_pkg, 相对路径, 行号)。

    缓存结果：本文件有两个用例都要这份边集，重复 AST 解析没有必要（~500 个文件）。
    """
    return list(_collect_edges_cached())


@lru_cache(maxsize=1)
def _collect_edges_cached() -> tuple[tuple[str, str, str, int], ...]:
    edges: list[tuple[str, str, str, int]] = []
    for pkg in PACKAGES:
        root = PROJECT_ROOT / pkg
        if not root.is_dir():
            continue
        for py in sorted(root.rglob("*.py")):
            for head, lineno in _imported_package_heads(py):
                if head in PACKAGES and head != pkg:
                    edges.append((pkg, head, py.relative_to(PROJECT_ROOT).as_posix(), lineno))
    return tuple(edges)


def test_package_dependencies_follow_allowed_edges():
    """不得出现矩阵之外的新依赖边（含函数内 import）。"""
    violations = []
    for source, target, rel_path, lineno in _collect_edges():
        if target in ALLOWED_EDGES.get(source, set()):
            continue
        if (rel_path, target) in NARROW_EXCEPTIONS:
            continue
        violations.append(f"{rel_path}:{lineno}  {source} → {target}")

    assert not violations, (
        "出现未登记的包级依赖边（如需保留，请在 ALLOWED_EDGES 或 NARROW_EXCEPTIONS 登记）：\n  "
        + "\n  ".join(violations)
    )


def test_agent_does_not_import_orchestration():
    """显式锚定本守卫的核心成果：agent 不得反向依赖 orchestration。

    失败信息比上面那条矩阵断言更直白，便于 review 时一眼看懂。
    """
    offenders = [
        f"{rel_path}:{lineno}"
        for source, target, rel_path, lineno in _collect_edges()
        if source == "agent" and target == "orchestration"
    ]
    assert not offenders, (
        "agent 反向 import 了 orchestration（2026-12-08 已断环，勿回退）:\n  "
        + "\n  ".join(offenders)
    )


def test_agent_package_does_not_reexport_agent_graph():
    """旧入口 `from agent import AgentGraph` 必须显式失败。

    防的是"为了兼容顺手加回 re-export" —— 那会让反向依赖原封不动地回来。
    （**不要**改成惰性转发：那只是把边藏进函数里，静态扫描看不见。）
    """
    import importlib

    agent_pkg = importlib.import_module("agent")
    with pytest.raises(ImportError, match="orchestration"):
        agent_pkg.AgentGraph  # noqa: B018  # 触发模块级 __getattr__


def test_orchestration_exposes_agent_graph():
    """新入口必须可用（否则断环的替代方案等于没落地）。"""
    from orchestration.app import AgentGraph as FromModule

    orch = pytest.importorskip("orchestration")
    assert orch.AgentGraph is FromModule

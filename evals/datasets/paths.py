"""金标数据路径的单一来源（2026-12-08 结构治理 P2-1）。

背景：`eval/`（数据）与 `evals/`（代码）并存 6 天、来自两条工作流，命名无法体现分工；
金标路径又散落在 10 个脚本里（`PROJECT_ROOT / "eval" / "xxx.json"`），目录一改就要全仓找。
现统一为 `evals/datasets/golden/`，路径只在下面定义一次。

`scripts/` 下的一次性 CLI 仍可能内联路径（它们各自 `sys.path` 引导，加 import 反而更脆）；
**新增代码请从这里取常量，不要再手写路径。**
"""

from __future__ import annotations

from pathlib import Path

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

AGENT_GOLDEN = GOLDEN_DIR / "agent_golden_set.json"
FILE_GOLDEN = GOLDEN_DIR / "file_golden_set.json"
ROUTER_INTENT = GOLDEN_DIR / "router_intent_set.json"
PRICE_GOLDEN = GOLDEN_DIR / "price_golden_set.json"
PRICE_CANDIDATES = GOLDEN_DIR / "price_golden_candidates.jsonl"
PRICE_REVIEW = GOLDEN_DIR / "price_golden_review.jsonl"
ROUTER_CANDIDATES = GOLDEN_DIR / "router_candidates.jsonl"
ROUTER_REVIEW = GOLDEN_DIR / "router_review.jsonl"
FIXTURES_DIR = GOLDEN_DIR / "fixtures"

__all__ = [
    "AGENT_GOLDEN",
    "FILE_GOLDEN",
    "FIXTURES_DIR",
    "GOLDEN_DIR",
    "PRICE_CANDIDATES",
    "PRICE_GOLDEN",
    "PRICE_REVIEW",
    "ROUTER_CANDIDATES",
    "ROUTER_INTENT",
    "ROUTER_REVIEW",
]

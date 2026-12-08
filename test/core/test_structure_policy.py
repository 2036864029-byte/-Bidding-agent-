"""顶层目录白名单守卫（2026-12-08 结构治理 P0）。

为什么按 `git ls-files` 而不是 `os.listdir`：
本地存在大量被 .gitignore 忽略的运行产物（`test_report/`、`node_modules/`、
`delivery_package/`、`DATA` 卷、`docker/*_data`），用目录扫描会把它们当违规；
真正需要 review 的是**进入版本库的**新顶层目录。

新增顶层目录时的正确做法：
  1) 在 PR 描述里回答「为什么不能放进已有包」
  2) 在 `docs/execution_plans/` 留一条决策记录
  3) 同步更新本文件的 `ALLOWED`

收紧节奏见 `docs/execution_plans/architecture_realignment_execution_plan_20261208.md` §6.4。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

#: 允许的顶层目录。改动此集合 = 一次显式的架构决策，必须出现在 PR diff 里。
ALLOWED = {
    ".github",
    "agent",
    "api",
    "channels",
    "core",
    "deploy",
    "docs",
    "evals",
    "frontend",
    "orchestration",
    "price_engine",
    "public_kb",
    "scripts",
    #: 保留：云端 bind mount + 会话记忆（`/app/DATA/checkpoints.sqlite`），
    #: 改名代价远大于收益，详见执行计划 §7.1。
    "DATA",
    # —— 以下 5 项是待清理的历史目录，每清一个就从这里删一个 ——
    "archive",
    "docker",
    "eval",
    "milvus",
    "test",
}


def _git_ls_files() -> list[str]:
    """仓库内所有被跟踪的文件（相对 POSIX 路径）。

    必须用 `-z`：默认输出会对非 ASCII 路径做 C 风格转义（`"docs/\\346\\226\\207..."`），
    中文文件名会让顶层目录名变成 `"docs` —— 守卫会误报（2026-12-08 实测踩到）。
    """
    if shutil.which("git") is None:
        pytest.skip("git 不可用，跳过结构守卫")
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        # 必须显式 UTF-8：Windows 下 text=True 走 locale(GBK)，中文路径直接 UnicodeDecodeError
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout
    return [p for p in out.split("\0") if p]


def _tracked_top_level() -> set[str]:
    """返回版本库中出现过的顶层目录名（只算含文件的目录）。"""
    tops: set[str] = set()
    for line in _git_ls_files():
        parts = line.split("/")
        if len(parts) > 1:
            tops.add(parts[0])
    return tops


def test_no_unexpected_top_level_directory():
    """新增顶层目录必须显式登记 —— 否则结构只能单向膨胀。"""
    actual = _tracked_top_level()
    unexpected = actual - ALLOWED
    assert not unexpected, (
        f"出现未登记的顶层目录: {sorted(unexpected)}\n"
        "新增目录必须在 PR 中说明理由，并同步 ALLOWED + 决策记录（见本文件 docstring）。"
    )


def test_golden_jsonl_assets_are_tracked():
    """评测标注资产必须入库。

    背景（2026-12-08）：`.gitignore` 的全局 `*.jsonl` 曾把 `eval/` 下 4 个人工标注文件
    静默排除，`git status` 毫无提示 —— 人工复核的劳动成果无声消失。
    """
    golden_dirs = [PROJECT_ROOT / "evals" / "datasets" / "golden"]
    existing = [d for d in golden_dirs if d.is_dir()]
    if not existing:
        pytest.skip("金标目录尚未建立（P2-1 之前）")

    tracked_names = {Path(p).as_posix() for p in _git_ls_files()}

    missing = []
    for d in existing:
        for f in d.glob("*.jsonl"):
            if f.relative_to(PROJECT_ROOT).as_posix() not in tracked_names:
                missing.append(f.name)
    assert not missing, (
        f"金标目录下这些 jsonl 未入库（.gitignore 的否定规则失效？）: {sorted(missing)}"
    )

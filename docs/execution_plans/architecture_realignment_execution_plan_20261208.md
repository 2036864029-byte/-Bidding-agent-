# 仓库结构治理执行计划（P0→P4）

- **制定日期**：2026-12-08
- **基线**：`main` @ `09dae59`（313 commits / 99 天）
- **触发**：外部结构审查（6 条批评）+ 复核结论（4 条成立 / 1 条部分成立 / 1 条事实错误）
- **总工时**：核心路径 **3 人日**（阶段 0 → P3）；含 P4 机制根治 **6–6.5 人日**
- **执行原则**：**先止损、再消除可见问题、最后才动代码空间**。每个阶段是一个独立 PR，每个 PR 都必须过 `local_ci` 全门禁。

---

## 0. 目标与非目标

### 目标（按优先级）

| 优先级 | 目标 | 判据 |
|---|---|---|
| **P0** | 止损：不再静默丢标注资产；不再长出新顶层目录 | 4 个 `.jsonl` 入库；结构守卫测试上线 |
| **P1** | 消除面试/新人第一眼可见的问题 | 根目录无废弃目录、无裸脚本；README 结构与代码一致 |
| **P2** | 目录收口：消除命名歧义 | 只有 `evals/`、只有 `deploy/`、只有 `tests/` |
| **P3** | `DATA` 路径收敛为单一常量（默认不改目录名） | `settings.DATA_DIR` 可用；`settings.py` 无字面 `"DATA"` |
| **P4** | 机制根治（可选） | 有 packaging；包级循环依赖归零 |

### 非目标（本计划明确**不做**）

- ❌ 不重写任何业务逻辑、不改 prompt、不动召回链
- ❌ 不把 `frontend/` 拆成独立仓库（它已经是标准 npm 工程，留在原地即可）
- ❌ 不做"十二层 DDD 改造"（`src/infrastructure/`、`src/domain/` 这类目录**没有对应的代码**，见 §8.4）
- ❌ 不重命名任何 Python 包名（`core` / `agent` / `price_engine` 等保持原名，理由见 §8.4）

---

## 1. 前置条件（开始前必须满足）

```powershell
# 1) 工作区当前有 13 处未提交改动（frontend + docs + deploy/ops），先收尾
git status --porcelain

# 2) 从最新 main 拉分支（main 受保护，禁止直推）
git checkout main && git pull
git checkout -b refactor/repo-structure-p0

# 3) 记录基线，便于任何阶段出问题时对照
.venv/Scripts/python.exe scripts/ci/local_ci.py        # 应全绿；不快照就无法证明"只是搬家"
git ls-files | ForEach-Object { ($_ -split '/')[0] } | Sort-Object -Unique
```

**基线条目**（供 review 对照）：

| 指标 | 基线值 |
|---|---|
| git 跟踪文件数 | 848 |
| 顶层目录数（git 跟踪） | 19 |
| 跟踪的 `DATA/` 文件 | 7（全部是评测金标） |
| `.py` 里 `sys.path.insert` | 95 处 |
| 顶层包 import 引用 | 1151 处（core 507 / public_kb 267 / agent 188 / evals 65 / price_engine 61 / api 27 / orchestration 24 / channels 12） |

---

## 2. 阶段优先级总览

| 阶段 | 内容 | 工时 | 风险 | 依赖 | 面试可见度 |
|---|---|---|---|---|---|
| 0 | 结构冻结 + 守卫测试 | 0.5 h | 极低 | — | 中 |
| **P0** | `.gitignore` 修正 + 4 个标注文件入库 + 放置规则 | 2 h | 低 | 阶段 0 | 低（但**止血价值最高**） |
| **P1** | 删 `archive/`、根目录归位、README 重写 | 0.5 天 | 极低 | P0 | **最高** |
| **P2** | `eval/`→`evals/`、`docker/`→`deploy/`、`tests/`→`tests/` | 1.5 天 | 中 | P1 | 高 |
| **P3** | `DATA` 路径常量收敛（**默认不改目录名**） | 0.5 天 | 低 | P2 | 低 |
| **P4** | packaging + `src/` 收口 + 断循环 | 2–4 天 | **高**（静默失败） | P3 | 中（**技术价值最高**） |

> **2026-12-08 修订**：P3 原定「`DATA/`→`data/`，1 天，风险中高」，归因错误（把本地 6.9 GB `raw_data` 当成风险源）。
> 实际：git 里 `DATA/` 只有 7 个金标文件（4.4 MB）；向量库在 Zilliz 云端（`MILVUS_URI` 非空 → host:port 失效），
> 本地 `milvus/volumes` 528 MB 是纯 dev 产物，与本计划无关。**风险与「数据体积」无关，只与「路径字符串被硬编码多少处」有关。**
> 故降级为「常量收敛」，目录名改名拆成可选的 §7.3。

> **建议决策点**：P3 结束后停下来评估一次。P0–P3 已消掉 6 条批评里的 4 条（`DATA` 大写那条按 §7.3 押后）；P4 的收益是工程能力（可拆分、可测试隔离），不是观感，可以单独排期。

---

## 3. 阶段 0：结构冻结与守卫测试

**目的**：先上锁，再搬家。否则清完一轮，下个工作流又加第 20 个目录。

### 3.1 新增 `tests/core/test_structure_policy.py`

按 **git 跟踪** 判定（不用 `os.listdir`），这样本地垃圾目录（`test_report/`、`node_modules/`、`delivery_package/`、`docker/*_data`）不会误报。

```python
"""顶层目录白名单守卫（2026-12-08 结构治理 P0）。

为什么按 `git ls-files` 而不是 `os.listdir`：
本地存在大量被 .gitignore 忽略的运行产物（test_report/ / node_modules/ /
delivery_package/ / DATA 卷 / docker/*_data），用目录扫描会把它们当违规；
真正需要 review 的是**进入版本库的**新顶层目录。

新增顶层目录时的正确做法：
  1) 在 PR 描述里回答「为什么不能放进已有包」
  2) 在 docs/execution_plans/ 留一条决策记录
  3) 同步更新本文件的 ALLOWED
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

#: 允许的顶层目录。改动此集合 = 一次显式的架构决策，必须出现在 PR diff 里。
#: 【P0 阶段先用当前 19 项】—— 然后随各阶段逐步收紧，见 §6.4 的收紧节奏表。
ALLOWED = {
    ".github",
    "agent", "api", "channels", "core", "deploy", "docs",
    "evals", "frontend", "orchestration", "price_engine",
    "public_kb", "scripts",
    "DATA",           # 保留：云端 bind mount + 会话记忆，改名代价 >> 收益（见 §7.1）
    # —— 以下 5 项是待清理的历史目录，每清一个就从这里删一个 ——
    "archive", "docker", "eval", "milvus", "test",
}


def _tracked_top_level() -> set[str]:
    if shutil.which("git") is None:
        pytest.skip("git 不可用，跳过结构守卫")
    out = subprocess.run(
        ["git", "ls-files"], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True
    ).stdout
    tops = set()
    for line in out.splitlines():
        parts = line.strip().split("/")
        if len(parts) > 1:
            tops.add(parts[0])
    return tops


def test_no_unexpected_top_level_directory():
    actual = _tracked_top_level()
    unexpected = actual - ALLOWED
    assert not unexpected, (
        f"出现未登记的顶层目录: {sorted(unexpected)}\n"
        "新增目录必须在 PR 中说明理由，并同步 ALLOWED + 决策记录（见本文件 docstring）。"
    )


def test_allowlist_has_no_stale_entries():
    """白名单里的目录必须真实存在，防止改名后残留（如 tests 改名后留下 test）。"""
    actual = _tracked_top_level()
    stale = {d for d in ALLOWED if d.startswith(".") is False and d not in actual}
    assert not stale, f"白名单中的目录已不存在（可能已改名）: {sorted(stale)}"
```

> ⚠️ **落地顺序很关键**：`ALLOWED` 在 P0 阶段先写**当前 19 项**（含 `archive` / `DATA` / `docker` / `eval` / `milvus` / `test`），
> 每清掉一个目录就从白名单删一个 —— 这样每个阶段都能绿，且**清理动作本身在白名单 diff 里可见**。
> 终态 15 项见 §6.4。第二个断言 `test_allowlist_has_no_stale_entries` 在 **P3 结束时才启用**
> （P2 阶段 `tests/` 与 `tests/` 可能并存一瞬，容易误报）。

### 3.2 验收门

```powershell
.venv/Scripts/python.exe -m pytest tests/core/test_structure_policy.py -v
.venv/Scripts/python.exe scripts/ci/local_ci.py lint test
```

---

## 4. 阶段 P0：止血（2 h）

### P0-1（**最高优先**）修复 `.gitignore`，让 4 个人工标注文件入库

**现状（已实测确认）**：`.gitignore:74` 的全局 `*.jsonl` 把评测标注资产静默排除，`git status` 无任何提示。

| 文件 | 大小 | 内容 | 现状 |
|---|---|---|---|
| `eval/router_candidates.jsonl` | 40 KB | 路由候选标注 | ❌ 未入库 |
| `eval/router_review.jsonl` | 45 KB | 人工复核记录 | ❌ 未入库 |
| `eval/price_golden_candidates.jsonl` | 11 KB | 价格金标候选 | ❌ 未入库 |
| `eval/price_golden_review.jsonl` | 12 KB | 价格人工复核 | ❌ 未入库 |

**改法**（在 `.gitignore` 的 `*.jsonl` 之后追加按目录白名单，与既有 `!DATA/eval_rag/*.jsonl` 同一风格）：

```gitignore
# *.jsonl 全局忽略（原始抓取数据），但**评测金标/标注必须入库** —— 按目录白名单放行。
# 教训：2026-12-08 发现 eval/ 下 4 个人工标注 jsonl 被静默忽略，git status 无提示。
!eval/**/*.jsonl
!evals/**/*.jsonl
!DATA/eval_rag/*.jsonl
!DATA/eval_multiturn/*.jsonl
```

**执行（顺序不能反）**：

```powershell
# ① 先改规则
#    （编辑 .gitignore，在 *.jsonl 之后插入上面 4 行）

# ② 验证规则真的生效 —— 这一步必须无输出，否则说明否定规则没匹配上
git check-ignore -v eval/router_review.jsonl
git check-ignore -v eval/price_golden_review.jsonl

# ③ 规则生效后再普通 add（不要用 -f：-f 会掩盖"规则其实没改对"）
git add eval/
git status --porcelain eval/          # 期望：4 个 A（新增）

# ④ 落库快照
git ls-files eval | Select-String "jsonl"   # 期望：≥4 条
```

> ⚠️ 否定规则（`!`）只能在**父目录未被忽略**时生效。`eval/` 本身没被忽略，所以 `!eval/**/*.jsonl` 成立；
> 但如果将来有人加了 `eval/*`，否定规则会静默失效 —— 这正是 P0 要加断言（见下）的原因。

> 修完后在 `test_structure_policy.py` 里追加一条断言，防止否定规则再次静默失效：
>
> ```python
> def test_eval_jsonl_assets_are_tracked():
>     """评测标注资产必须入库：漏掉 = 人工标注的劳动成果无声消失。"""
>     import subprocess
>     tracked = subprocess.run(["git", "ls-files", "eval"], cwd=PROJECT_ROOT,
>                              capture_output=True, text=True, check=True).stdout
>     on_disk = {p.name for p in (PROJECT_ROOT / "eval").glob("*.jsonl")}
>     missing = on_disk - {Path(x).name for x in tracked.splitlines()}
>     assert not missing, f"eval/ 下这些 jsonl 未入库（.gitignore 否定规则失效？）: {sorted(missing)}"
> ```
>
> （P2-1 把 `eval/` 合并进 `evals/datasets/golden/` 后，本条断言的 glob 路径要同步改。）

### P0-2 把"放置规则"写进 CONTRIBUTING（5 行）

追加到 `CONTRIBUTING.md` 第六章「测试规范」之前，作为新的一节：

```markdown
## 六、目录与模块放置规则

1. 新代码优先放进已有包（`core` / `agent` / `api` / `channels` / `orchestration` / `price_engine` / `public_kb` / `evals`）。
2. 要新增**顶层目录**，PR 描述必须回答「为什么不能放进已有包」，并附一条决策记录。
3. 数据只允许一个根目录（当前 `DATA/`，由 `settings.DATA_DIR` 唯一定义）。新增数据目录必须复用该常量，
   不得在代码里再手写路径 —— 云端 `DATA/` 是 bind mount，写错路径不会报错只会丢数据。
4. 目录名**不得与任何顶层包同名**（历史事故：`tests/core/` 遮蔽 `core`，导致 CI 141 条收集错误）。
5. `tests/core/test_structure_policy.py` 是这条规则的机械守卫，白名单变更必须在 PR diff 中可见。
```

### P0-3 验收门

```powershell
git ls-files eval | Select-String "jsonl"        # 期望：≥4 条
git check-ignore -v eval/*.jsonl                 # 期望：无输出
.venv/Scripts/python.exe scripts/ci/local_ci.py  # 期望：全绿
```

**回滚**：单 PR 内 3 个文件（`.gitignore` / `CONTRIBUTING.md` / 守卫测试），`git revert` 即恢复。

---

## 5. 阶段 P1：消除可见问题（0.5 天）

### P1-1 删除 `archive/`

只 2 个文件（`migrate_milvus_cloud.py`、`rebuild_and_verify.py`，39 行），Git 历史即存档。

```powershell
git rm -r archive/
# 顺手清理引用（每处都要改，否则 lint/exclude 配置与实际不符）
```

需同步修改的位置（已核实）：

| 文件 | 改什么 |
|---|---|
| `pyproject.toml:56` | `extend-exclude` 去掉 `"archive"` |
| `.pre-commit-config.yaml:38` | `exclude:` 正则去掉 `archive\|` |
| `.dockerignore:19` | 删 `archive/` |
| `README.md:168` | 删"archive/ 历史数据迁移工具"一行 |
| `AGENTS.md` / `CLAUDE.md` | "Archived one-off scripts"段删除 `archive/` 条目 |
| `docs/*` | `git grep -n "archive/" -- docs` 逐条处理（历史计划文档可保留，标注"已删除"） |

### P1-2 根目录归位

| 文件 | 现状 | 处理 |
|---|---|---|
| `generate_test_sets.py`（22 KB，已跟踪） | 裸躺在根目录，而 `scripts/` 已有 94 个脚本 | `git mv generate_test_sets.py scripts/gen_test_sets.py`，更新引用 |
| `组件工作机制.md`（44 KB，已跟踪） | 根目录文档 | `git mv 组件工作机制.md docs/组件工作机制.md` |
| `chunking-optimization-plan.html`（未跟踪） | 本地临时产物 | 删除或移入 `docs/` |
| `知识库交接_20260901.zip`（4.5 MB，未跟踪） | 本地交付包 | 移出仓库（放进 `delivery_package/`，已被忽略） |
| `简历_*.md`（未跟踪，2 个） | **个人简历** | **移出仓库**，不要入库 |
| `.env.bak_2026*` / `.env.bak_before_*`（未跟踪） | 含真 key 的历史备份 | 删除（`.gitignore` 的 `.env.bak*` 已覆盖，但物理文件别放在工作区） |

```powershell
git mv generate_test_sets.py scripts/gen_test_sets.py
git mv 组件工作机制.md docs/组件工作机制.md
# 更新引用（README / docs / .gitignore）
git grep -n "generate_test_sets" -- "*.md" "*.py" "*.yml"
```

### P1-3 重写 README「项目结构」（**观感收益最大的一步**）

现状 `README.md:137-173` 列的是 **P6 之前的**结构：`public_kb/rag_engine.py`、`config.py`、`contracts.py`、`chunk_ids.py`、`services/`、`agent/nodes/knowledge_qa.py` —— 全部已删除；同时缺 `api/`、`core/`、`orchestration/`、`price_engine/`、`evals/`、`deploy/`、`frontend/`。

**做法**：对着 `git ls-files` 生成，不要手写。终态结构（P2/P3 完成后）：

```
ztb_demo/
├── agent/              # LangGraph 骨架：build_graph / router / registry / nodes
├── api/                # FastAPI：server / deps / schemas / middleware
├── channels/           # 外部渠道：feishu（推送 + 回调 + 心跳）
├── core/               # 平台层：config / rdb / vectorstore / llm / observability / protocol
├── orchestration/      # supervisor 多智能体调度 + handoff
├── price_engine/       # 价格/标讯查询引擎（节点逻辑 + rendering）
├── public_kb/          # RAG 引擎：ingestion / retrieval / generation / guardrails
├── evals/              # 评测代码 + 金标数据（原 eval/ 并入 datasets/golden/）
├── tests/              # pytest（原 tests/）+ 诊断脚本
├── scripts/            # 运维 / 数据清洗 / CI 门禁（含 ci/local_ci.py）
├── deploy/             # 统一部署：api / langfuse / mineru / models / web / ops / docker
├── frontend/           # 独立前端工程（Vite + React 19 + TS）
├── docs/               # 架构、执行计划、复盘
└── DATA/               # 本地数据（gitignored，只放行评测金标）；云端是 bind mount，见 §7
```

### 验收门

```powershell
git ls-files | ForEach-Object { ($_ -split '/')[0] } | Sort-Object -Unique   # 期望：18 项（19 − archive）
.venv/Scripts/python.exe scripts/ci/local_ci.py                              # 期望：全绿
```

**回滚**：`archive/` 删除是独立 commit，可单独 revert；README/文档改动无行为影响。

---

## 6. 阶段 P2：目录收口（1.5 天）

### 6.1 P2-1 `eval/` → `evals/datasets/golden/`

**为什么**：`eval/`（纯数据）与 `evals/`（代码包）相差 6 天、来自两个工作流，命名无法体现分工 → 改错文件族是必然的。

```powershell
# eval/ 整体搬进 evals/datasets/golden（fixtures/ 是金标引用的招标文件样本，一并带走）
git mv eval evals/datasets/golden
git ls-files evals/datasets/golden    # 期望：9 个文件（5 json + 4 fixtures .md）+ 4 个 jsonl
```

**关键改进：建立单一来源**（防止以后再散落）。新增 `evals/datasets/paths.py`：

```python
"""金标数据路径的单一来源。

历史问题：金标路径散落在 10 个脚本里（PROJECT_ROOT / "eval" / "xxx.json"），
目录一改就要逐个找；这里收敛成常量，后续搬目录只改本文件。
"""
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
```

**需改的引用点**（已核实，共 10 处；改完用下面 grep 复核）：

| 文件 | 行 |
|---|---|
| `scripts/diag_gate_criteria.py` | 32 |
| `scripts/diag_requires_retrieval.py` | 29 |
| `scripts/gen_router_candidates.py` | 31 |
| `scripts/gen_price_candidates.py` | 37–39 |
| `scripts/run_price_golden.py` | 74 |
| `scripts/run_router_intent_eval.py` | 202 |
| `scripts/run_agent_trace_eval.py` | 37（help 文本） |
| `evals/runners/agent_trace.py` | 98 及 docstring |
| `evals/trace_feedback.py` | `merge_into_golden` |
| `tests/evals/test_agent_golden_set.py` | 1（docstring） |

```powershell
# 复核：不应再有裸 "eval/" 路径拼接
git grep -n "['\"/]eval/" -- "*.py"
# 允许残留：docs/ 下的历史计划文档（不改）
```

**验收门**：

```powershell
.venv/Scripts/python.exe -m pytest tests/evals -v
.venv/Scripts/python.exe scripts/run_router_intent_eval.py --help
.venv/Scripts/python.exe scripts/ci/local_ci.py
```

### 6.2 P2-2 `docker/` → `deploy/docker/`（**含 1.4 GB 本地数据卷，必须先停容器**）

**为什么**：`deploy/` 已经是部署收口目录（6 个子目录 + `deploy.sh`），`docker/` 是漏网的兄弟；更糟的是它把**配置与 1.44 GB 运行时数据**混在同一个目录名下，`rm -rf docker/` 的爆炸半径远超预期。

**执行顺序（不可颠倒）**：

```powershell
# ① 先确认容器已停，释放文件句柄（Windows 下被占用的 .ibd 会导致搬迁失败）
docker compose -f docker/mysql/docker-compose.yml down
docker compose -f docker/infra/docker-compose.yml down

# ② 跟踪文件用 git mv（配置 + 建表脚本）
#    git mv 对目录走 rename，未跟踪的 mysql_data/ pg_data/ redis_data 也会一起跟过来
git mv docker deploy/docker

# ③ 确认 1.44 GB 数据卷确实跟着目录挪了位置（这一步不通过就不要继续）
Test-Path deploy/docker/mysql/mysql_data     # 期望 True
Test-Path deploy/docker/infra/pg_data        # 期望 True
Test-Path deploy/docker/infra/redis_data     # 期望 True
# 只有在 ② 之后 docker/ 仍残留未跟踪数据时（罕见），才需要手工搬：
#   Move-Item docker/mysql/mysql_data deploy/docker/mysql/mysql_data
```

> ⚠️ 若 `docker/mysql/mysql_data` 下的 `.ibd` 被运行中的容器占用，Windows 上 rename 会失败（`Access denied`）。
> 所以 ① 的 `down` 必须成功执行后再做 ②。

**同步修改**：

| 文件 | 改什么 |
|---|---|
| `.gitignore:99-105` | `docker/mysql/mysql_data/` → `deploy/docker/mysql/mysql_data/`；`docker/infra/pg_data/`、`redis_data/` 同理 |
| `.gitattributes:12` | `docker/**` → `deploy/**`（`deploy/**` 已在第 11 行，删除第 12 行即可） |
| `.dockerignore:26` | `docker/` 删除（`deploy/` 已在第 25 行） |
| `README.md`、`CONTRIBUTING.md`、`AGENTS.md`、`CLAUDE.md` | 所有 `docker compose -f docker/...` 命令 |
| `docs/*` | `git grep -n "docker/" -- docs` 逐条 |

**`milvus/` 的处理（本阶段只搬 compose，不搬 volume）**：

```powershell
git mv milvus deploy/milvus
# compose 的 volume 仍指向原路径（见 P3 一起搬），先保证 `docker compose config` 通过
docker compose -f deploy/milvus/docker-compose.yml config > $null
```

> `milvus/volumes/` 528 MB 是**纯本地 dev 卷**：云端走 Zilliz（`.env.server:119` `MILVUS_URI` 非空 → host:port 失效）。
> 所以本计划**不碰它**，也不需要为它做任何回归验证；`git mv milvus deploy/milvus` 会连它一起 rename（秒级、纯本地），
> 若不想搬，先把 `volumes/` 移出到别处，或直接 `git mv milvus/docker-compose*.yml deploy/milvus/` 只搬配置。

```powershell
# 复核
git grep -n "[^/]docker/" -- "*.py" "*.yml" "*.yaml" "*.toml" "*.md" "*.sh"
```

**验收门**：

```powershell
docker compose -f deploy/docker/mysql/docker-compose.yml config   # 期望：无报错，volumes 路径指向新位置
docker compose -f deploy/docker/infra/docker-compose.yml config
docker compose -f deploy/milvus/docker-compose.yml config
.venv/Scripts/python.exe scripts/ci/local_ci.py
```

**回滚**：`git mv deploy/docker docker`（数据卷随之回退）后重启容器。**建议单独一个 commit，且当天不要同时动生产**。

### 6.3 P2-3 `tests/` → `tests/`

```powershell
git mv test tests
```

**必须同步的清单**（已核实，共 64 处代码/配置引用；文档 500+ 处可批量替换）：

| 文件 | 行 | 现值 → 新值 |
|---|---|---|
| `pyproject.toml` | 85 | `testpaths = ["test"]` → `["tests"]` |
| `pyproject.toml` | 56 | `extend-exclude` 的 `"tests/legacy"` → `"tests/legacy"` |
| `pyproject.toml` | 76 | `"tests/**" = ["E402"]` → `"tests/**"` |
| `pyproject.toml` | 84–92 | 追加 `--import-mode=importlib`（见下） |
| `scripts/ci/local_ci.py` | 47 | `CONTRACT_DIR = ROOT / "test" / "contract"` |
| `scripts/ci/local_ci.py` | 61 | `PY_PACKAGES` 里的 `"test"` |
| `scripts/ci/local_ci.py` | 159 | `"pytest", "tests/"` |
| `scripts/ci/local_ci.py` | 176 | `"pytest", "tests/contract"` |
| `scripts/ci/ratchet.py` | 45 | `PY_PACKAGES` 里的 `"test"` |
| `.pre-commit-config.yaml` | 34 | `files:` 正则 `...|test)/` |
| `.pre-commit-config.yaml` | 38 | `exclude:` 正则 |
| `.pre-commit-config.yaml` | 45 | `entry: ... pytest tests/contract` |
| `.github/workflows/ci.yml` | 77 | `uv run pytest tests/ -q` |
| `.github/workflows/ci.yml` | 108 | `uv run pytest tests/contract -v` |
| `.dockerignore` | 24 | `tests/` |
| `tests/core/test_dependency_isolation.py` | 19 | 无需改（包名不变），但 P4 会用到 |

**顺手根治 `tests/core` 遮蔽**（`docs/踩坑_本地绿CI红.md` R2 的事故根因）：

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
# importlib 模式不把测试文件所在目录插进 sys.path，
# 从此 tests/core/ 不可能遮蔽 core/（历史事故：CI 141 条 No module named 'core.config'）
addopts = "-q --strict-markers --import-mode=importlib"
```

> ⚠️ 切 `importlib` 后，`tests/` 内若有靠 `sys.path` 隐式相对导入的用例会暴露出来。
> 这是**预期收益**（把隐式依赖变显式），但要预留 1–2 h 修。

**文档批量替换**（648 处 / 111 文件，其中 47 个是 `docs/` 历史计划）：

```powershell
# 只替换"路径语义"的 tests/，避免误伤 latest/ 之类；先 dry-run 看命中
git grep -n "(?<![A-Za-z0-9_])tests/" -- "*.md"
# 建议：docs/ 下的**历史执行计划不改**（它们是当时的事实记录），只改
#   README.md / CONTRIBUTING.md / AGENTS.md / CLAUDE.md / docs/project_overview.md / docs/踩坑_本地绿CI红.md
```

**验收门**：

```powershell
.venv/Scripts/python.exe -m pytest tests/ -q          # 必须与 Python -m 方式一致
.venv/Scripts/python.exe scripts/ci/local_ci.py        # 含 contract + frontend
# 关键验证：模拟 CI 的 console-script 调用方式
.venv/Scripts/python.exe -m pytest tests/ -q --import-mode=importlib
```

### 6.4 白名单的收紧节奏（每个阶段都要改这里）

| 阶段 | `ALLOWED` 变更 | 目录数 | 启用哪个断言 |
|---|---|---|---|
| P0 | 当前 19 项（含 5 个待清理目录 + `DATA`） | 19 | 仅 `test_no_unexpected_top_level_directory` |
| P1 结束 | 删 `archive` | 18 | 同上 |
| P2-1 结束 | 删 `eval` | 17 | 同上 |
| P2-2 结束 | 删 `docker`、`milvus` | 15 | 同上 |
| P2-3 结束 | 删 `test`、加 `tests` | 15 | 同上 |
| **P3-7.2 结束** | 无变更（只改常量值，**不动目录名**） | **15（终态）** | **追加** `test_allowlist_has_no_stale_entries` |

终态 `ALLOWED`（15 项，注意第 6 项是 `DATA` 而非 `data` —— 见 §7.1 的事实表）：

```python
ALLOWED = {
    ".github",
    "agent", "api", "channels", "core", "DATA", "deploy", "docs",
    "evals", "frontend", "orchestration", "price_engine",
    "public_kb", "scripts", "tests",
}
```

> 若将来做了 §7.3（真改名），把这里的 `"DATA"` 换成 `"data"` 即可 —— 守卫会立刻告诉你是否有残留。
> stale 断言放在 P3 而非 P2 启用：P2 阶段 `tests` 与 `test` 可能并存一瞬，容易误报。

---

## 7. 阶段 P3：`DATA` 路径收敛（0.5 天，**默认不改目录名**）

### 7.1 先澄清事实（避免按"数据体积"排期）

| 事实 | 实测 | 含义 |
|---|---|---|
| git 里的 `DATA/` | 7 个文件 / **4.4 MB**（全是评测金标 jsonl） | 数据早已不入库，这条批评第一轮就已被否掉 |
| 本地 `DATA/` 磁盘 | **7.0 GB**，其中 `raw_data` **6.9 GB / 1658 文件** | 纯 dev 构建产物（PDF + MinerU 中间件）。`git mv` 走 NTFS rename，**不会搬这 7 GB** |
| 向量库 | `.env.server:119` `MILVUS_URI=https://in03-…zilliz.com.cn`；URI 非空时 `MILVUS_HOST:PORT` 失效 | 云端是 **Zilliz 云向量库**；本地 `milvus/volumes` 528 MB 纯 dev，**本计划不碰** |
| MySQL | 云端 `ztb_mysql` 容器；本地 `docker/mysql/mysql_data` 1.4 GB 是副本 | 本地卷纯 dev；只在 P2-2 影响"停容器再 rename"的执行顺序 |
| **云端 `/app/DATA`** | ① `docker-compose.yml:63,113` 挂 `../../DATA:/app/DATA`，**prod 覆盖层没有 `volumes` 段 → 服务器同样挂载**；② `.env.server:96` `CHECKPOINTER_BACKEND=sqlite`、`:137` `CHECKPOINTER_SQLITE_PATH=/app/DATA/checkpoints.sqlite`；③ 飞书健康检查读 `/app/DATA/feishu_heartbeat.json`；④ `deploy.sh:153` 在服务器 `mkdir -p DATA` 写 `deploy_history.jsonl` | **这才是 P3 唯一的真实风险点，且和本地数据无关** |

**结论**：P3 要解决的不是"数据太大"，而是——`DATA` 这个字符串被硬编码在约 **79 处**
（`settings.py` 5 + `.py` 74 + compose 4 + Dockerfile 1），而它**同时是云端的运行时契约**。
路径没有单一来源，任何一次改名都只能靠 grep 兜底 —— 这才是"静默故障"的温床。

### 7.2 必做：把路径收敛成常量（**不动目录名，零停机**）

`core/config/settings.py` 顶部加模块级常量（现在 224/346/411/417/998 五处各自拼 `_PROJECT_ROOT`）：

```python
#: 运行时数据根目录 —— 全项目唯一来源。改名时只改这一行。
#: ⚠️ 云端是 bind mount（`../../DATA:/app/DATA`）：会话记忆 /app/DATA/checkpoints.sqlite、
#:    飞书心跳 /app/DATA/feishu_heartbeat.json 都在里面。改名必须同步 compose + .env.server。
DATA_DIR = os.path.join(_PROJECT_ROOT, "DATA")
```

五处替换为 `os.path.join(DATA_DIR, ...)`。再新增 `scripts/_paths.py`（脚本侧唯一来源，**渐进迁移，不阻塞**）：

```python
ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "DATA"
RAW_DATA = DATA_DIR / "raw_data"
```

**收益**：79 处降为 1 个定义；以后真要改名 = 改 1 行 + compose 4 行 + `.env.server` 1 行。

### 7.3 可选：真把 `DATA/` 改名成 `data/`（约 0.5 天 + 一次停机窗口）

**三件事必须同时做，缺一即静默故障**：

| # | 改什么 | 位置 |
|---|---|---|
| 1 | 代码 | `settings.py` 的 `DATA_DIR` 常量 + `scripts/_paths.py`（做完 7.2 就只是改值） |
| 2 | compose | `deploy/api/docker-compose.yml:63`、`:113` 的 `../../DATA`；`:108`、`:123` 的 `/app/DATA/...` |
| 3 | 服务器 | `.env.server:137` 的 `CHECKPOINTER_SQLITE_PATH`；服务器上 `DATA/` 改名 |

**只做 1、不做 2/3 的后果（静默）**：compose 找不到宿主目录 → Docker **自动创建空 `DATA/`** 并正常启动
→ `/app/DATA/checkpoints.sqlite` 落到容器层 → **每次 redeploy 所有用户会话记忆归零，日志无一条报错**。
飞书侧心跳写不进去 → 健康检查判不健康 → `restart: unless-stopped` 反复重启。

**Windows 本地必须两段式**（大小写不敏感文件系统上 `git mv DATA data` 静默无操作）：

```powershell
# ① 确认没有进程持有 checkpoints.db / WAL
Get-Process python* | Where-Object { $_.Path -like "*ztb_demo*" } | Select-Object Id, Path
# ② 两段式（6.9 GB raw_data 走 NTFS rename，秒级，不真拷）
git mv DATA _data_rename_tmp
git mv _data_rename_tmp data
# ③ 确认 7 个跟踪的金标仍在位
git ls-files data
```

> **建议**：这一轮只做 7.2。7.3 等下次必须动服务器时一起做 —— 为命名规范单独开停机窗口不划算。
> 但 7.2 必须做：它让 7.3 从"grep 全仓"变成"改 3 个地方"。

### 验收门

```powershell
# 7.2 完成后：常量生效、行为零变化、云端未动
.venv/Scripts/python.exe -c "from core.config.settings import DATA_DIR; print(DATA_DIR)"
.venv/Scripts/python.exe scripts/ci/local_ci.py
docker compose -f deploy/api/docker-compose.yml config | Select-String "DATA"   # 期望：仍为原路径
```

---

## 8. 阶段 P4：机制根治（可选，2–4 天）

> **决策点**：P0–P3 结束（3.5 人日）后评估。P4 的收益是**工程能力**而非观感：
> 让"第二个运行入口 / 按层测试隔离 / 拆分服务"从"做不到"变成"可以规划"。

### 8.1 P4-1 补 packaging（0.5 天，先做这个）

**为什么**：`pyproject.toml` 没有 `[build-system]`，项目从未被安装成包；能 import 全靠 CWD，这才是 95 处 `sys.path.insert` 的根因。

```toml
[build-system]
requires = ["setuptools>=65,<70"]      # 与既有约束一致（pymilvus 2.4.x 需要 pkg_resources）
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]                          # P4-2 搬进 src/ 后改为 ["src"]
include = ["agent*", "api*", "channels*", "core*", "orchestration*",
           "price_engine*", "public_kb*", "evals*"]
```

```powershell
.venv/Scripts/python.exe -m pip install -e . --no-deps
# 验证：任意目录下都能 import（这是 95 处 sys.path hack 可以删掉的依据）
cd $env:TEMP; D:\agent_project\ztb_demo\.venv\Scripts\python.exe -c "import core, agent; print(core.__file__)"
```

**Dockerfile 必须同步**（`deploy/api/Dockerfile:92` 目前是 `--no-install-project`，会跳过安装）：

```dockerfile
# ① 保留依赖层缓存，但允许安装本项目（可编辑安装不需要，装普通包即可）
RUN uv sync --frozen --no-dev \
    && rm -rf /root/.cache /tmp/*
# ② 或在纯 PYTHONPATH 方案下：
# ENV PYTHONPATH=/app
```

**风险**：若 `uv sync` 改动导致 base 镜像 tag（`uv.lock` 哈希）失配，会触发一次完整依赖重装（见 Dockerfile 注释的自愈逻辑）。**在 CI 的 build-base job 上先验证**。

### 8.2 P4-2 `src/` 收口（1.5–2 天）

**先纠正一个常见的误解**：搬进 `src/` **不需要改 1151 处 import**——`from core.config.settings import Settings` 一字不改，只要 `src` 在路径里。真正的成本是下面这张表：

| 类别 | 数量 | 文件 |
|---|---|---|
| `sys.path.insert(0, ROOT)` 补丁 | 95 | `scripts/*`（80+）、`api/cli.py`、`agent/__main__.py`、`public_kb/__main__.py`、`tests/*` |
| 包名/路径硬编码的守卫与门禁 | 6 | `local_ci.py:61`、`ratchet.py:45`、`.pre-commit-config.yaml:34/38/50`、`test_dependency_isolation.py:19` |
| 字面路径守卫 | 18 条 | `test_legacy_path_allowlist.py:41-60`（`"public_kb/config.py"` → `"src/public_kb/config.py"`） |
| `pyproject.toml` | 6 处 | `extend-exclude`、5 条 `per-file-ignores`、`pythonpath` |
| Dockerfile | 3 处 | 7 行 `COPY`、`WORKDIR`、import 冒烟 `:121` |
| compose / `.dockerignore` | 3 处 | build `context: ../..`、忽略项 |
| `mypy` | 1 处 | `files` 范围 |

**执行要点**：

```powershell
# 只搬包，不改包名 —— 理由见 §8.4
New-Item -ItemType Directory src -ErrorAction SilentlyContinue
git mv agent api channels core orchestration price_engine public_kb evals src/
# 门禁/脚本里的路径批量改
#   pythonpath = ["src", "."]
#   PY_PACKAGES 仍是包名（不随目录变），但 ruff 的 per-file-ignores 路径要加 src/
```

**验收门（必须全部通过，缺一不可）**：

```powershell
# ① 本地全门禁
.venv/Scripts/python.exe scripts/ci/local_ci.py

# ② 两种调用方式都跑（R5：本地不等价）
.venv/Scripts/python.exe -m pytest tests/ -q
.venv/Scripts/python.exe -m pytest tests/ -q -p no:cacheprovider

# ③ import 归属断言（防止"看着绿、其实命中的是旧路径"）
.venv/Scripts/python.exe -c "import core; assert 'src' in core.__file__, core.__file__; print(core.__file__)"

# ④ 容器冒烟（Dockerfile:116-122 已有 import 冒烟，扩展它）
docker build -f deploy/api/Dockerfile -t ztb-smoke .
docker run --rm ztb-smoke python -c "import core, agent.graph, orchestration.supervisor, price_engine, public_kb, channels.feishu, api.server; print('OK')"
```

### 8.3 P4-3 打断包级循环依赖（1 天，**可与 P4-2 解耦**）

这是**真正有价值的架构调整**，且和目录无关。当前 3 组互引（已核实）：

| 循环 | 正向边 | 反向边（问题所在） |
|---|---|---|
| `agent ↔ orchestration` | `orchestration/supervisor.py:32` → `agent.registry` | `agent/graph.py:207` → `orchestration.main_graph`（注释自承"延迟：避免循环"） |
| `agent ↔ api` | `api/server.py:31` → `agent.AgentGraph` | `agent/__main__.py:18` → `api.cli` |
| `core ↔ public_kb` | `public_kb` → `core`（多处） | `core/jobs/cpu_pool.py:87` → `public_kb.ingestion.parse_tool` |

> **2026-12-08 更新**：前两组已解决 —— `agent ↔ orchestration` 见 PR #2
> （组合根迁至 `orchestration/app.py`），`core ↔ public_kb` 见 PR #3
> （上传解析 worker 迁至 `api/upload_worker.py`，core 依赖归零）。
> `agent ↔ api` 保留为**窄例外**（`python -m agent` 入口薄转发，非设计耦合）。
> 守卫：`tests/core/test_dependency_direction.py`。详见
> `break_agent_orchestration_cycle_plan_20261208.md` §13。
>
> 下文 §8.3 的"修法"保留为**当时的方案记录**；其中"协议注入"一项经实测有坑
> （Windows spawn 子进程注册表为空 → 静默失效），实际改用"搬 worker"。见 §8.4 与断环计划 §8.2。

**修法（按优先级）**：

1. **`core ↔ public_kb`（必须先修）**：`core` 是平台层，不能依赖业务引擎。
   把 `parse_file` 适配器移到 `public_kb`，在 `core` 里定义 `ParseHandler` 协议 + 注册表，由 `api/server.py` 启动时注入。
2. **`agent ↔ orchestration`**：`agent/graph.py` 改成接受 `supervisor_builder: Callable` 参数，默认值为 `None`（不 import `orchestration`），由 `agent/__init__.py` 或 `api` 注入。
3. **`agent ↔ api`**：把 `api/cli.py` 的 CLI 实现保留，`agent/__main__.py` 保持薄壳（这是**合理的入口依赖**，可以声明为允许边而不是修）。

**产出物（关键）**：`tests/core/test_dependency_direction.py` —— 一张允许边矩阵 + 一次静态扫描：

```python
#: 允许的包级依赖边（source -> {targets}）。新增边必须改这里。
ALLOWED_EDGES = {
    "core":          set(),                       # 平台层，不依赖任何业务包
    "public_kb":     {"core"},
    "price_engine":  {"core"},
    "agent":         {"core", "public_kb", "price_engine"},
    "orchestration": {"core", "agent"},
    "channels":      {"core"},
    "api":           {"core", "agent", "channels", "price_engine", "orchestration"},
    "evals":         {"core", "agent", "public_kb"},
}
# 断言：扫描每个包的顶层 import 语句，不得出现 ALLOWED_EDGES 之外的边
```

> 这个测试的价值和 `test_legacy_path_allowlist.py` 一样：**把架构约束变成会红的测试**，
> 而不是文档里的一句"注意分层"。

### 8.4 为什么不重命名包名（也不建 `src/domain/`、`src/infrastructure/`）

外部审查建议的 `src/{domain,infrastructure}/` 目录树，本计划**明确不采纳**：

| 建议 | 问题 | 结论 |
|---|---|---|
| `src/domain/` ← `price_engine` | 改包名要动 61 处 import + `test_legacy_path_allowlist.py` 的映射表 + `registry` 引用；收益是"听起来更像 DDD"，无任何工程收益 | ❌ 只搬位置，不改名 |
| `src/infrastructure/` ← `milvus/` | **`milvus/` 里没有代码**（3 个 compose/bat 文件）。真正的适配器在 `core/vectorstore`、`core/rdb`、`core/cache` —— 建一个装不存在的代码的目录 | ❌ 目录不存在的前提就不成立 |
| `src/public_kb` 缺失 | 审查漏了最大的一块（71 文件 / 267 处 import） | ✅ 本计划纳入 `src/public_kb` |
| 重命名所有包 | 1151 处 import 全部要改；且包名已是**对外契约**（`api` 与 `frontend` 的 reply_type 契约、`evals` 的 import 路径、文档里的 300+ 处引用） | ❌ 包名保持 |

**结论**：`src/` 的价值是**路径隔离**（强制"从安装位置导入"而不是"从 CWD 撞运气"），
不是"改成看起来更专业的分层名"。**只搬不改名**，P4-2 的工时才能压在 2 天以内。

---

## 9. 每阶段通用验收门

任何阶段合并前，**四条全绿**才算完成：

```powershell
# ① 全门禁（lint / test / contract / frontend，约 2.5 min）
.venv/Scripts/python.exe scripts/ci/local_ci.py

# ② 两种调用方式一致（本地绿 ≠ CI 绿，见 docs/踩坑_本地绿CI红.md R5）
.venv/Scripts/python.exe -m pytest tests/ -q
#    再模拟"藏起 .env"跑一遍（.env 未入库，git checkout 恢复不了，必须改名）
Rename-Item .env .env.__hidden; .venv/Scripts/python.exe -m pytest tests/ -q; Rename-Item .env.__hidden .env

# ③ 结构守卫
.venv/Scripts/python.exe -m pytest tests/core/test_structure_policy.py tests/core/test_dependency_isolation.py -v

# ④ 覆盖率不倒退（棘轮，0.15pp 容差）
.venv/Scripts/python.exe scripts/ci/ratchet.py lint
.venv/Scripts/python.exe scripts/ci/ratchet.py coverage --report coverage.json
```

---

## 10. 风险登记表

| 风险 | 触发阶段 | 后果 | 缓解 |
|---|---|---|---|
| **静默降级**：所有节点包了 `_with_fallback()`，路径错不报错只降级 | P4 | 线上"有回答但是残的"，极难发现 | 每阶段跑容器 import 冒烟（`Dockerfile:116-122` 已有）；P4 加 `assert 'src' in core.__file__` |
| **数据卷改名失败**：容器在跑时 rename 被文件句柄拒绝 | P2 | `Access denied`，搬家做到一半 | 先 `down` 容器；1.44 GB 与 528 MB 都是**纯本地 dev 卷**，git 与云端均不涉及，真搬不了就重建 |
| **云端 `DATA` 挂载错位**：只改代码不改 compose / `.env.server` | P3-7.3 | Docker 自动建空目录并正常启动 → **云端会话记忆每次 redeploy 归零，无报错**；飞书心跳写不进去 → 容器反复重启 | 三处必须同改（§7.3 表格）；本计划默认只做 7.2，不改目录名 |
| **大小写改名失败**：Windows/macOS 不敏感，`DATA`→`data` 静默无操作 | P3-7.3 | 以为改了其实没改 | 强制两段式 `_tmp` 中转；`git ls-files data` 必须非空 |
| **`importlib` 模式暴露隐式导入** | P2 | 少数用例失败 | 预留 1–2 h；这是收益不是退步（把隐式依赖变显式） |
| **base 镜像 tag 失配** | P4 | 触发一次完整依赖重装（933 MB） | 先在 `cd.yml` 的 `build-base` job 验证；P4 单独排期，不与发版同天 |
| **CI 与本地不一致** | 全部 | R1–R5 已知坑 | 严格按 §9 四条验收门，尤其"两种调用方式" |

---

## 11. 回滚策略

| 阶段 | 回滚动作 | 数据影响 |
|---|---|---|
| P0 | `git revert <sha>`（3 个文件） | 无 |
| P1 | `git revert`（`archive/` 是独立 commit） | 无 |
| P2-1 | `git mv evals/datasets/golden eval` + revert | 无 |
| P2-2 | `git mv deploy/docker docker`（数据卷随之回退）+ 重启容器验证 | 需重启容器 |
| P2-3 | `git mv tests test` + revert | 无 |
| P3-7.2 | `git revert`（只动 `settings.py` + 新增 `scripts/_paths.py`） | 无（目录名与云端口径均未变） |
| P3-7.3 | `git mv data _tmp && git mv _tmp DATA` + **同步回滚 compose 与 `.env.server`** | 需一次停机窗口；漏改任一处 = 云端会话记忆静默清零 |
| P4 | 保留旧目录一个 release 周期（`git mv` 可逆），Docker 保留上一版镜像 | 无 |

**通用原则**：每个阶段**只用一个 commit**，commit message 写明"纯结构调整，零行为变更"，便于 `git revert` 和 review。

---

## 12. 排期与 PR 切分

| PR | 分支 | 内容 | 工时 | 可并行 |
|---|---|---|---|---|
| #1 | `refactor/repo-structure-p0` | 阶段 0 + P0（守卫 + gitignore + 放置规则） | 0.5 天 | — |
| #2 | `refactor/repo-structure-p1` | P1（archive 删除 + 根目录归位 + README 重写） | 0.5 天 | 与 #3 可并行（改的文件不重叠） |
| #3 | `refactor/repo-structure-p2a` | P2-1（eval 合并 + `paths.py`） | 0.5 天 | ✅ |
| #4 | `refactor/repo-structure-p2b` | P2-2（docker → deploy/docker） | 0.5 天 | ❌ 需 downtime |
| #5 | `refactor/repo-structure-p2c` | P2-3（test → tests + importlib） | 0.5 天 | ❌ 建议最后，牵连最广 |
| #6 | `refactor/data-path-constant` | P3-7.2（`DATA_DIR` 常量收敛，**不改目录名**） | 0.5 天 | ✅ 无需停机 |
| #7 | `refactor/packaging` | P4-1（build-system） | 0.5 天 | — |
| #8 | `refactor/break-cycles` | P4-3（循环依赖 + 方向守卫） | 1 天 | 与 #7 可并行 |
| #9 | `refactor/src-layout` | P4-2（`src/` 收口） | 1.5–2 天 | 依赖 #7 |

**关键路径**：`#1 → #2 → #5 → #6`（0.5 + 0.5 + 0.5 + 0.5 = **2 天**）；加 #3/#4 共 3 天；P4 串行 3–3.5 天。

---

## 13. 完成标准（Definition of Done）

### P0–P3 完成时（核心路径）

- [ ] `git ls-files` 的顶层目录 = 15 项，且等于 `test_structure_policy.ALLOWED`（终态，含 `DATA`）
- [ ] `eval/`、`docker/`、`tests/`、`milvus/`、`archive/` 均不存在（被正面目录取代）；`DATA/` **按设计保留**
- [ ] `git check-ignore -v eval/*.jsonl` 无输出；4 个标注文件已入库
- [ ] `from core.config.settings import DATA_DIR` 可用，`settings.py` 中不再有字面 `"DATA"` 拼接
- [ ] README 结构区与 `git ls-files` 一致（用脚本核对，不靠肉眼）
- [ ] 根目录仅剩 15 个目录：7 个后端包（`agent`/`api`/`channels`/`core`/`orchestration`/`price_engine`/`public_kb`）+ `evals`/`deploy`/`docs`/`frontend`/`scripts`/`tests`/`DATA` + `.github`，加若干根配置文件
- [ ] `local_ci.py` 全绿；`ratchet coverage` 不倒退
- [ ] 容器能起、`/health` 通过、会话记忆可落盘、Milvus 集合数不变

### P4 完成时（可选）

- [ ] 从任意目录可 `import core`（`pip install -e .` 生效）
- [ ] `sys.path.insert` 从 95 处降到 ≤ 5 处（仅保留需要改 CWD 的入口）
- [ ] `test_dependency_direction.py` 绿；`core` 的允许边为空集
- [ ] Docker 构建期 import 冒烟覆盖 8 个包

---

## 14. 附：本计划固化进仓库的三条"防复发"机制

1. **`tests/core/test_structure_policy.py`** —— 新顶层目录必须显式改白名单 → 一定出现在 diff 里 → review 必看。
2. **`CONTRIBUTING.md` 第 6 节放置规则** —— 把"零摩擦"变成"一次显式决策"（新增目录要回答"为什么不放进已有包"）。
3. **`evals/datasets/paths.py` + `scripts/_paths.py`** —— 路径单一来源。历史上 `eval/` 的路径散在 10 个脚本、`DATA/` 散在 74 处 `.py`，这是同类问题反复出现的直接原因。

> 这三条的共同点：**都不是文档，而是会红的测试或唯一的常量来源**。
> 本仓库已经证明机械门禁比文档有效（ruff 棘轮、hermetic 闸门、旧路径守卫都长期生效）。
> 结构治理沿用它即可，不需要再写一份"架构规范"文档。

---

## 15. 执行记录（2026-12-08，分支 `refactor/repo-structure`）

P0 → P3 已按本计划的优先级实施完毕，**每阶段一个独立 commit，全部在 `local_ci` 全绿后提交**。

| # | commit | 阶段 | 关键改动 |
|---|---|---|---|
| 1 | `f5b668f` | 阶段 0 + P0 | 结构守卫 `tests/core/test_structure_policy.py`；`.gitignore` 修全局 `*.jsonl`（4 个人工标注入库）；CONTRIBUTING 新增第六节放置规则（后续章节重编号，`§8.2`→`§9.2`） |
| 2 | `5b05476` | P1 | 删除 `archive/`；`generate_test_sets.py`→`scripts/gen_test_sets.py`；`组件工作机制.md`→`docs/`；清 `.dockerignore`/`pre-commit`/`pyproject`/AGENTS/CLAUDE/project_overview 引用 |
| 3 | `0946f43` | P2-1 | `eval/`→`evals/datasets/golden/`；新增 `evals/datasets/paths.py`；10 处引用更新；**修好一条失效守卫**（见下） |
| 4 | `b978c1d` | P2-2 | `docker/`→`deploy/docker/`、`milvus/`→`deploy/milvus/`（含 1.44 GB + 528 MB 本地卷 rename）；4 个 compose `config --quiet` 全 exit 0 |
| 5 | `739aac8` | P2-3 | `test/`→`tests/`（200 文件）；`--import-mode=importlib`；5 处硬编码 `"test"/"golden"` 路径修正；门禁/CI/文档同步 |
| 6 | `6ed55eb` | P3 | `settings.DATA_DIR` 常量收敛 + `scripts/_paths.py`；**目录名保留**（见 §7.1） |

**终态**：顶层目录 19 → **15**（`.github` + `agent`/`api`/`channels`/`core`/`deploy`/`docs`/`evals`/`frontend`/`orchestration`/`price_engine`/`public_kb`/`scripts`/`tests` + `DATA`）。

### 执行中发现的两个真问题（计划外）

1. **`test/core/test_dependency_isolation.py` 的守卫从未生效**：它检查 `eval.`，而实际包名是 `evals.`
   —— `module == "eval"` 与 `startswith("eval.")` 两个条件都不匹配 `evals.runners`。
   已在 P2-1 改为按包名首段比对，并同时覆盖 `evals`（现行）与 `eval`（历史名）。
   教训与 `test_hermetic_gate.py` 同源：**守卫本身也需要元测试**。
2. **`git ls-files` 的中文路径转义会污染结构守卫**：默认输出把非 ASCII 路径写成
   `"docs/\346\226\207..."`，顶层目录名变成 `"docs` → 守卫误报。已改用 `-z` + 显式 UTF-8
   （Windows 下 `text=True` 走 GBK 会直接 `UnicodeDecodeError`）。

### 与计划的偏差（均为主动收窄，理由已记在对应 commit）

| 偏差 | 原因 |
|---|---|
| P1-3 README 结构重写挪到最后一次提交 | 若在 P1 就写死 `test/`、`docker/`，P2 会立刻把它改回错的状态。改为全部 rename 完成后一次写准，并补上 `evals/`、`deploy/`、`core/` 等缺失项 |
| P2-1 未让 10 个 CLI 脚本改用 `paths.py` | 这些一次性脚本各自做 `sys.path` 引导，逐个加 import 比改字面路径更脆；`paths.py` 供 `evals/` 内部与新增代码使用，脚本渐进迁移 |
| P3 只做常量收敛、不改目录名 | `DATA/` 是云端 bind mount（`/app/DATA/checkpoints.sqlite` 存会话记忆 + 飞书心跳），改名需一次停机窗口且三处同改；本轮把改名成本降到 3 处，留给下次动服务器时做（§7.3） |
| P4 未执行 | 计划即标注为可选决策点（packaging + `src/` + 断循环，2–4 天，静默失败风险最高），需单独排期 |

### 仍待人工处理（本计划未自动执行）

以下为**未跟踪的本地文件**，删除属于破坏性操作，留给作者决定：

- `简历_实习经历_招投标智能助手.md`、`简历_项目经历_招投标智能助手.md`（个人简历）
- `知识库交接_20260901.zip`（4.5 MB 交付包）、`chunking-optimization-plan.html`
- `.env.bak_20260912_183053`、`.env.bak_before_deepagent_20260913_224343`（含历史密钥，建议删除）

均已列入 `.gitignore`，不会入库；只是工作区观感问题。

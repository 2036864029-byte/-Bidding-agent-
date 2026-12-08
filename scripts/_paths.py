"""脚本侧路径常量 —— 运行时数据目录的单一来源（2026-12-08 结构治理 P3）。

背景：`DATA/` 曾被硬编码在 74 个脚本里（`Path("DATA/raw_data/...")`），
改名只能全仓 grep，漏一处就是静默故障（云端 `DATA/` 是 bind mount，
路径不一致时 Docker 自动建空目录并正常启动 —— 会话记忆归零且无报错）。

约定：
  * **新脚本请从这里取常量**，不要再手写 `"DATA/xxx"`；
  * 历史脚本渐进迁移即可（一次性 CLI 不易出错，不强制一次性改完）；
  * 与 `core.config.settings.DATA_DIR` 保持同一个语义（本文件不 import core，
    避免脚本启动时拉起 dotenv / 校验链路）。

用法：
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts._paths import DATA_DIR, RAW_DATA

（`scripts/` 没有 __init__.py，按文件路径导入亦可；若不便 import，
  至少把根目录的计算统一为 `Path(__file__).resolve().parents[1]`。）
"""

from __future__ import annotations

from pathlib import Path

#: 仓库根目录（scripts/ 上溯一级）
ROOT = Path(__file__).resolve().parents[1]

#: 运行时数据根目录 —— 与 core.config.settings.DATA_DIR 同义，改名时两处同步
DATA_DIR = ROOT / "DATA"
RAW_DATA = DATA_DIR / "raw_data"
WORK_DIR = DATA_DIR / "work"
EVAL_RAG_DIR = DATA_DIR / "eval_rag"
EVAL_MULTITURN_DIR = DATA_DIR / "eval_multiturn"

#: 评测/诊断输出目录（gitignored）
TEST_REPORT_DIR = ROOT / "test_report"

__all__ = [
    "DATA_DIR",
    "EVAL_MULTITURN_DIR",
    "EVAL_RAG_DIR",
    "RAW_DATA",
    "ROOT",
    "TEST_REPORT_DIR",
    "WORK_DIR",
]

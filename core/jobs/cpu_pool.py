# 功能：CPU 密集任务的独立进程池（避免与请求链路抢 GIL）。
"""CPU 密集任务的独立进程执行。

**为什么需要**（实测）：PDF 解析是 CPU / GIL 密集（PyMuPDF + 段落化/分块逻辑）。
跑在应用进程内时，5 个并发上传会把同期提问的延迟 p95 从 **3.41s 拉到 6.29s（+84%）**
—— 请求链路本身是 IO 密集（LLM/检索都是远端），却被解析抢走 GIL 时间片。
把解析放到独立进程后，主进程的 GIL 不再被解析占用。

**边界**：只用于「纯计算、输入输出都可序列化」的任务。任何需要访问应用进程内状态
（file_store / 会话 / 图实例）的逻辑**必须留在主进程**——本模块只跑解析、把结果
（dict）带回来，落库仍由主进程做。

⚠️ **平台差异（重要）**：
  - Linux：默认 `fork` → 子进程直接继承父进程内存，**无重导入开销**（部署环境即此）。
  - Windows：只有 `spawn` → 子进程会**重新 import 父进程的 `__main__`**（即
    `api.server`，含模块级 `app = create_app()`），每个子进程一次性付 ~2-5s 建图开销。
    本地开发可接受；也可设 `CPU_POOL_ENABLED=false` 退回主进程执行。

**边界（2026-12-08 收敛）**：本模块是**通用**进程池，只提供 `run_cpu_task` /
`reset_cpu_pool`，**不再承载具体业务 worker** —— 上传解析的 worker 已迁至
`api/upload_worker.py`，避免平台层（core）反向依赖业务包（core→public_kb）。

worker 函数必须是**模块级顶层函数**（可 pickle），并放在**调用方所在包**里
（而非本模块），重型依赖在函数体内惰性导入，避免子进程 import 时被牵连。
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Optional

from core.config.profiles import profile_int, runtime_profile

logger = logging.getLogger(__name__)

_pool: Optional[ProcessPoolExecutor] = None


def enabled() -> bool:
    return os.getenv("CPU_POOL_ENABLED", "true").lower() in {"1", "true", "yes"}


def pool_workers() -> int:
    """解析进程池大小：显式 `CPU_POOL_WORKERS` > profile（local 8 / online 2）。"""
    return max(1, profile_int("CPU_POOL_WORKERS", local=8, online=2))


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        # B8：默认 2 时 5 个并发上传只有 2 个在跑、其余排队（实测解析 5.2~10.3s）。
        # 但「8」是按 16 核开发机定的；线上 2 核 3.3G 取 2（RUNTIME_PROFILE=online）。
        # 每个 worker 解析过图片后会常驻约 96MB OCR 模型，进程池不回收 worker。
        workers = pool_workers()
        _pool = ProcessPoolExecutor(max_workers=workers)
        logger.info(
            "CPU_POOL 初始化: max_workers=%d (RUNTIME_PROFILE=%s)",
            workers,
            runtime_profile(),
        )
    return _pool


def run_cpu_task(fn: Any, *args: Any) -> Any:
    """把 CPU 密集函数提交到独立进程执行并等待结果。

    `CPU_POOL_ENABLED=false` 时退回**当前线程同步执行**（本地调试/排查用）。
    """
    if not enabled():
        return fn(*args)
    return _get_pool().submit(fn, *args).result()


def reset_cpu_pool() -> None:
    """关闭池（测试/关停用）。"""
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


__all__ = [
    "enabled", "run_cpu_task", "reset_cpu_pool",
]

# 功能：运行形态 profile（local / online）——只决定「与机器资源相关」的并发默认值。
"""运行形态 profile。

背景（2026-11-30）：线上是 2 核 / 3.3G，但 `CPU_POOL_WORKERS` 等默认值是按
16 核开发机定的（默认 8），线上没有显式设置时直接继承 → 8 个解析进程常驻。
手工维护两份 `.env` 一定会漂移（本次就是 `.env.server` 写了 2、服务器 `.env`
漏同步）。

约定：
  - `RUNTIME_PROFILE=local`（默认，开发机 / CI）——行为与历史完全一致；
  - `RUNTIME_PROFILE=online`——机器相关并发取保守值（见各字段的 local/online）；
  - **显式环境变量永远优先**于 profile 默认值（线上临时调参不必改代码）；
  - profile 只影响默认值，**不得**用来分叉业务逻辑（否则本地测的路径线上不走）。

与上游速率相关的参数（`RATE_LIMIT_*`、超时）不按 profile 分档：那是业务策略，
不该随部署机器变化。
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

PROFILES = ("local", "online")
_DEFAULT_PROFILE = "local"
_WARNED: set[str] = set()


def runtime_profile() -> str:
    """当前运行形态（未设置 = local；未知值告警一次并回退 local）。"""
    raw = (os.getenv("RUNTIME_PROFILE") or _DEFAULT_PROFILE).strip().lower()
    if raw not in PROFILES:
        if raw not in _WARNED:
            _WARNED.add(raw)
            logger.warning(
                "未知 RUNTIME_PROFILE=%r，按 local 处理（可选：%s）",
                raw,
                "/".join(PROFILES),
            )
        return _DEFAULT_PROFILE
    return raw


def is_online() -> bool:
    return runtime_profile() == "online"


def profile_int(name: str, *, local: int, online: int) -> int:
    """读整数配置：显式 env > profile 默认值。"""
    raw = os.getenv(name)
    if raw is not None and raw.strip() != "":
        return int(raw)
    return online if is_online() else local


__all__ = ["PROFILES", "is_online", "profile_int", "runtime_profile"]

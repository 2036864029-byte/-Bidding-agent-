"""运行形态 profile（local / online）回归。

约定（core/config/profiles.py）：
  - 未设 RUNTIME_PROFILE = local，行为与历史完全一致（CI / 开发机）；
  - online 只改「与机器资源相关」的并发默认值（2C/3.3G 线上取保守值）；
  - 显式环境变量永远优先于 profile 默认值；
  - 未知 profile 告警并回退 local，不炸启动。
"""

from __future__ import annotations

from core.config.profiles import profile_int, runtime_profile
from core.config.settings import Settings

#: 会被 profile 影响且测试需要清干净的变量
_PROFILED_ENVS = (
    "MAX_INFLIGHT_REQUESTS",
    "CHAT_THREAD_LIMIT",
    "QUERY_POOL_MAX_WORKERS",
    "SQL_POOL_MAX_WORKERS",
    "JOB_QUEUE_WORKERS",
    "CPU_POOL_WORKERS",
    "EMBEDDING_MAX_WORKERS",
    "PDF_TIERED_FAST_MAX_WORKERS",
)


def _clear(monkeypatch) -> None:
    for env in _PROFILED_ENVS:
        monkeypatch.delenv(env, raising=False)


def test_profile_defaults_to_local(monkeypatch):
    monkeypatch.delenv("RUNTIME_PROFILE", raising=False)
    assert runtime_profile() == "local"


def test_unknown_profile_falls_back_to_local(monkeypatch):
    monkeypatch.setenv("RUNTIME_PROFILE", "staging")
    assert runtime_profile() == "local"


def test_local_profile_keeps_legacy_defaults(monkeypatch):
    monkeypatch.setenv("RUNTIME_PROFILE", "local")
    _clear(monkeypatch)
    s = Settings()

    assert s.runtime_profile == "local"
    assert s.max_inflight_requests == 128
    assert s.chat_thread_limit == 128
    assert s.query_pool_max_workers == 32
    assert s.sql_pool_max_workers == 32
    assert s.job_queue_workers == 2
    assert s.cpu_pool_workers == 8
    assert s.embedding_max_workers == 4
    assert s.pdf_tiered_fast_max_workers == 4


def test_online_profile_uses_conservative_defaults(monkeypatch):
    monkeypatch.setenv("RUNTIME_PROFILE", "online")
    _clear(monkeypatch)
    s = Settings()

    assert s.runtime_profile == "online"
    assert s.max_inflight_requests == 24
    assert s.chat_thread_limit == 32
    assert s.query_pool_max_workers == 8
    assert s.sql_pool_max_workers == 8
    assert s.job_queue_workers == 1
    assert s.cpu_pool_workers == 2
    assert s.embedding_max_workers == 2
    assert s.pdf_tiered_fast_max_workers == 2
    # 不变量：线程池仍 ≥ 闸门（否则闸门形同虚设）
    assert s.chat_thread_limit >= s.max_inflight_requests


def test_explicit_env_wins_over_profile(monkeypatch):
    monkeypatch.setenv("RUNTIME_PROFILE", "online")
    monkeypatch.setenv("MAX_INFLIGHT_REQUESTS", "7")
    monkeypatch.setenv("CPU_POOL_WORKERS", "3")
    s = Settings()

    assert s.max_inflight_requests == 7
    assert s.cpu_pool_workers == 3


def test_profile_int_precedence(monkeypatch):
    monkeypatch.delenv("RUNTIME_PROFILE", raising=False)
    monkeypatch.delenv("ZZZ_WORKERS", raising=False)
    assert profile_int("ZZZ_WORKERS", local=8, online=2) == 8

    monkeypatch.setenv("RUNTIME_PROFILE", "online")
    assert profile_int("ZZZ_WORKERS", local=8, online=2) == 2

    monkeypatch.setenv("ZZZ_WORKERS", "5")
    assert profile_int("ZZZ_WORKERS", local=8, online=2) == 5

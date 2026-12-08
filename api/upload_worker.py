# 功能：上传解析的进程池 worker（2026-12-08 自 core.jobs.cpu_pool 迁入）。
"""上传解析的进程池 worker —— 必须是**模块级顶层函数**（可 pickle 到子进程）。

**为什么从 `core.jobs.cpu_pool` 搬到这里**（2026-12-08）：
``core`` 是平台层，不应依赖业务 / RAG 包。原实现把本函数放在
``core/jobs/cpu_pool.py``，函数体内 ``from public_kb.ingestion.parse_tool import ...``
使得 ``core → public_kb`` 成了一条真实的包级依赖边（守卫已长期以"窄例外"放行）。
本 worker 的**唯一调用方是 api 的上传路径**（``api/server.py::_parse_upload``），
故归属 ``api``；``core.jobs.cpu_pool`` 只保留通用进程池（run_cpu_task / reset）。

**为什么用 HTTP 上传而不是让 LLM 调工具**：见
``public_kb/ingestion/parse_tool.py`` —— 解析+清洗是**共享工具**（api 上传与 doc_qa
共用），不是 RAG 私有步骤。本函数只是它的**进程池适配器**，不改变工具的归属。

⚠️ 平台差异（与搬迁前一致，勿改成"注入 handler"）：
  - Linux ``fork``：子进程继承父进程内存，直接可用。
  - Windows ``spawn``：子进程**重新 import 本模块**执行函数体，因此 ``parse_file``
    继续在函数体内**惰性导入** —— 若改成"父进程注册 handler、子进程查表"，
    Windows 上表是空的 → 上传解析**静默失效**（这正是本仓库最忌讳的失败形态）。
"""

from __future__ import annotations


def parse_file_worker(data: bytes, name: str) -> dict:
    """在独立进程里解析上传文件，返回**可序列化**的结果。

    只做解析、不碰任何进程内状态（file_store 等由主进程负责落库）。
    """
    from public_kb.ingestion.parse_tool import parse_file

    r = parse_file(data, source_name=name)
    return {
        "source_name": r.source_name,
        "source_format": r.source_format,
        "markdown": r.markdown,
        "preview": r.preview,
        "chunk_count": r.chunk_count,
        "diagnostics": r.diagnostics,
    }


__all__ = ["parse_file_worker"]

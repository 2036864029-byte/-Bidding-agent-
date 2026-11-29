# ============================================================
# ztb 主程序（业务应用）镜像
# ============================================================
# 边界：本镜像只装**业务代码 + 运行期依赖**，**不含模型、不含 torch**
#   - embedding / rerank / MinerU 是**独立服务**，通过 HTTP base_url 调用
#   - 因此体积约 1~1.5GB（对比：模型服务镜像 ~4GB+）
#   - 这条边界是 P6 清理死依赖（-915MB）的直接收益
#
# ── 分层设计（2026-11-28）：依赖层与代码层解耦 ──────────────────
#   BASE_IMAGE 有两种取值，**同一个 Dockerfile 都成立**：
#     ① `<SWR>/ztb-base:<uv.lock 哈希>`（CI / 生产）
#        → 依赖已就绪，下面的 `uv sync` 命中缓存、产出 0 字节层，
#          日常发版只推几 MB 的代码层（此前要重传 933 MB）
#     ② `python:3.11-slim`（本地开发默认，保持零改动）
#        → 下面的 `uv sync` 会完整装一遍依赖，行为与拆分前完全一致
#
#   ⚠️ **`uv sync` 这一层必须留着**，它是"自愈兜底"：
#      万一 base 镜像过期（新增了依赖但没重建 base），这里会把缺的补装进
#      一个**增量层**（几十 MB），而不是缺依赖硬跑。
#      删掉它 → 忘建 base 就会在运行期 ImportError，而本项目的节点都包了
#      `_with_fallback()`，表现为"功能静默降级"而不是报错，极难发现。
#
# 基础镜像走 ARG：本机 Docker Hub 可达用默认值；**服务器 Docker Hub 直连不通**，
# 构建时传 `--build-arg BASE_IMAGE=docker.m.daocloud.io/library/python:3.11-slim`
#
# 构建（仓库根目录执行）：
#   docker compose -f deploy/api/docker-compose.yml up -d --build
# ============================================================
ARG BASE_IMAGE=python:3.11-slim
FROM ${BASE_IMAGE}

# pip 走阿里云镜像：本机与服务器实测均可达（pypi.org 跨境在服务器上仅 36~60 KB/s）
# UV_NO_CACHE=1：uv 默认把下载/解包缓存留在 /root/.cache，**实测占 891 MB**。
# 别删这一行。base 镜像里已设过，这里重复声明是为了 ②（纯 python 基础镜像）也成立。
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ \
    PIP_TRUSTED_HOST=mirrors.aliyun.com \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1

# uv：base 镜像里已有则跳过（`||` 保证幂等，避免多一次无谓的 pip 解析）
RUN command -v uv >/dev/null 2>&1 || pip install --no-cache-dir uv

WORKDIR /app

# ① 再拷一次依赖清单
#    对 ①（ztb-base）：内容与 base 里的一致 → 本层与下面的 `uv sync` 全部命中缓存
#    对 ②（纯 python）  ：与拆分前的行为一致
#    对「lock 变了但 base 没重建」：这里与 base 的不一致 → 触发补装（自愈）
COPY pyproject.toml uv.lock ./

# ② 依赖自愈层（正常情况 0 产物；base 过期时补装增量）
RUN uv sync --frozen --no-dev --no-install-project \
    && rm -rf /root/.cache /tmp/*

# ③ 业务代码（含包内的运行时资源：
#    core/config/profiles/models.yaml、orchestration/routing_rules.yaml 等）
#    改代码只会让下面这几层失效 —— 这正是"日常发版只推几 MB"的原因
COPY agent/ ./agent/
COPY api/ ./api/
# channels/ 是运行期依赖：api/server.py 在 create_app() 里**无条件**导入
# channels.feishu.push（未配 FEISHU_APP_ID 时该推送器是 no-op）。漏拷会导致
# 容器启动即 ModuleNotFoundError，而不是功能降级 —— 2026-12 实测踩过。
COPY channels/ ./channels/
COPY core/ ./core/
COPY orchestration/ ./orchestration/
COPY price_engine/ ./price_engine/
COPY public_kb/ ./public_kb/

# 数据目录（检查点/缓存/manifest）：运行时用卷挂载，先建好保证可写
RUN mkdir -p /app/DATA

ENV PATH="/app/.venv/bin:$PATH" \
    API_HOST=0.0.0.0 \
    API_PORT=8000

# ── 构建期 import 冒烟（在 push 之前就等于跑过了）──────────────────
# 为什么要在构建期抓：本项目所有业务节点都包了 `_with_fallback()`，
# 运行期**缺依赖不会报错**，只会静默降级成一句友好提示 —— 线上看着"有回答"，
# 实际是残的。只有 import 能把"代码 import 了但依赖里没有"这类问题提前炸出来。
# 覆盖每个一级入口：漏装任何一类依赖（DB / 向量库 / 飞书 / 路由）都会在这里失败。
RUN python -c "import importlib; [importlib.import_module(m) for m in ('core', 'agent.graph', 'orchestration.supervisor', 'price_engine', 'public_kb', 'channels.feishu', 'api.server')]" \
    && echo "IMPORT_SMOKE_OK"

EXPOSE 8000

# 用 python 做健康检查（slim 镜像无 curl）
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"

# 入口：python -m api.server（读 API_HOST/API_PORT/API_WORKERS 等环境变量）
CMD ["python", "-m", "api.server"]

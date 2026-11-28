#!/usr/bin/env bash
# ============================================================
# deploy/deploy.sh —— 在目标服务器上执行的部署脚本
# ============================================================
# 由 .github/workflows/cd.yml 的 deploy job 上传后执行：
#     scp deploy/deploy.sh <host>:/tmp/ztb-deploy.sh
#     ssh <host> "bash -n /tmp/ztb-deploy.sh"
#     ssh <host> "IMAGE=... bash /tmp/ztb-deploy.sh"
#
# 为什么独立成文件而不是写在 workflow 的 heredoc 里：
#   1. heredoc 嵌在 YAML 里，引号/缩进/CRLF 任何一处出错都很难定位
#      （2026-11-28 实际踩到：`Invalid workflow file: Unrecognized named-value`、
#       以及 `bash: /tmp/x.sh: No such file or directory`）；
#   2. 独立文件可以在 CI 里用 `bash -n` 先做语法检查，错了不碰线上；
#   3. 本地/服务器都能直接跑，排障时不用"改 workflow 再触发一次"。
#
# 约定：
#   - 所有入参只从环境变量读，不接收位置参数；
#   - 本文件**不含**任何 IP、口令、写死的镜像仓库地址；
#   - 所有网络命令都有超时，任何一步卡住都会在有限时间内失败而不是挂着。
# ============================================================

set -euo pipefail

# ── 必填环境变量（缺任何一个立即失败，不等到一半才炸）──────────────
: "${IMAGE:?缺少 IMAGE，例如 <registry>/<namespace>/<repo>:<tag>}"
: "${TARGET_SHA:?缺少 TARGET_SHA（commit sha，用于核对镜像里的 revision 标签）}"
: "${SWR_REGISTRY:?缺少 SWR_REGISTRY}"
: "${SWR_USERNAME:?缺少 SWR_USERNAME}"
: "${SWR_PASSWORD:?缺少 SWR_PASSWORD}"

# ── 可选环境变量（有合理默认值，路径不算敏感信息）──────────────────
DEPLOY_DIR="${DEPLOY_DIR:-/root/ztb_demo}"
API_CONTAINER="${API_CONTAINER:-ztb-api}"
FEISHU_CONTAINER="${FEISHU_CONTAINER:-ztb-feishu}"

COMPOSE_BASE="${DEPLOY_DIR}/deploy/api/docker-compose.yml"
COMPOSE_PROD="${DEPLOY_DIR}/deploy/api/docker-compose.prod.yml"

# 网络类命令的超时（秒）：宁可失败，也不要让 CI 任务挂在半空
T_LOGIN=60
T_PULL=900
T_UP=300
T_CURL_CONNECT=3
T_CURL_MAX=5

log() { printf '== %s ==\n' "$*"; }

# ── 0. 前置检查：compose 文件必须已在位（由 runner 用 scp 推过来）──────
log "0/5 前置检查"
[ -d "$DEPLOY_DIR" ] || { echo "部署目录不存在: $DEPLOY_DIR" >&2; exit 1; }
[ -f "$COMPOSE_BASE" ] || { echo "缺少 compose 文件: $COMPOSE_BASE" >&2; exit 1; }
[ -f "$COMPOSE_PROD" ] || { echo "缺少 compose 覆盖文件: $COMPOSE_PROD" >&2; exit 1; }
echo "部署目录: $DEPLOY_DIR"
echo "目标镜像: $IMAGE"
echo "目标提交: $TARGET_SHA"

cd "$DEPLOY_DIR"

# ── 1. 登录镜像仓库 ───────────────────────────────────────────────
log "1/5 登录镜像仓库 $SWR_REGISTRY"
printf '%s' "$SWR_PASSWORD" \
  | timeout "$T_LOGIN" docker login -u "$SWR_USERNAME" --password-stdin "$SWR_REGISTRY"

# ── 2. 拉取镜像并核对 revision 标签 ───────────────────────────────
# 只"拉到了镜像"不够：必须确认拉到的**就是这次 commit 的产物**，
# 否则部署成功但版本不对，比失败更难查。
log "2/5 拉取镜像"
timeout "$T_PULL" docker pull "$IMAGE"

REVISION="$(docker image inspect "$IMAGE" --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true)"
if [ -z "$REVISION" ] || [ "$REVISION" = "<no value>" ]; then
    echo "镜像缺少 org.opencontainers.image.revision 标签，无法确认版本: $IMAGE" >&2
    exit 1
fi
if [ "$REVISION" != "$TARGET_SHA" ]; then
    echo "镜像版本与目标提交不一致：镜像=$REVISION 目标=$TARGET_SHA" >&2
    exit 1
fi
echo "版本核对通过：$REVISION"

# compose 里写的是 image: ztb-api:latest，这里把刚拉下来的产物指过去
docker tag "$IMAGE" ztb-api:latest

# ── 3. 重建容器 ───────────────────────────────────────────────────
# --force-recreate：restart / 普通 up -d 都不会重读环境变量
# --wait：由 compose 阻塞到各容器健康（或超时失败）——把"等健康"交给 compose，
#         脚本里就不需要手写重试循环；超时后下面的单次检查会立刻报错退出。
log "3/5 重建容器 api + feishu"
timeout "$T_UP" docker compose \
    -f "$COMPOSE_BASE" \
    -f "$COMPOSE_PROD" \
    up -d --no-build --force-recreate --wait --wait-timeout 240 api feishu

# ── 4. 健康检查（单次，不重试）────────────────────────────────────
check_health() {
    local name="$1"
    local status
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$name" 2>/dev/null || echo "missing")"
    if [ "$status" != "healthy" ]; then
        echo "容器 $name 状态异常：$status" >&2
        echo "----- $name 最近 50 行日志 -----" >&2
        docker logs --tail 50 "$name" >&2 || true
        exit 1
    fi
    echo "容器 $name: healthy"
}

log "4/5 健康检查"
check_health "$API_CONTAINER"
check_health "$FEISHU_CONTAINER"

# ── 5. 端口层冒烟 ─────────────────────────────────────────────────
# 容器 healthy 只说明 healthcheck 过了；这里再确认端口真的在服务。
# 用 localhost 而非 IP 字面量：本文件约定不含任何 IP。
log "5/5 健康接口冒烟"
curl -fsS --connect-timeout "$T_CURL_CONNECT" --max-time "$T_CURL_MAX" \
    http://localhost:8000/health
echo

log "部署完成"
echo "运行中镜像: $(docker inspect "$API_CONTAINER" --format '{{.Image}}')"
echo "对应提交  : $REVISION"

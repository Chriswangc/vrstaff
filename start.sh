#!/usr/bin/env bash
# ============================================================
# VRstaff 一键启动脚本
# ============================================================
# 用法:
#   ./start.sh              # 启动全部（Neo4j + 后端 + 前端）
#   ./start.sh start        # 同上
#   ./start.sh stop         # 停止全部
#   ./start.sh status       # 查看运行状态
#   ./start.sh logs backend # 跟踪后端日志（frontend 同理）
#   ./start.sh seed         # 强制重新导入知识图谱 + 向量数据
#
# 启动链路:
#   环境检查 → .env 初始化 → Neo4j 容器(等健康) → Python venv
#   → 依赖安装 → 数据种子(已导过则跳过) → 后端(等健康) → 前端
# ============================================================

set -u

# ---------- 路径与常量 ----------
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

# ---------- 运行时数据根 (单一真相源) ----------
# 宿主侧所有运行时数据(Neo4j / PostgreSQL / 模型 / BM25 索引 / 上传 / 工作区)都在
# 这个根下:
#   - compose 用 ${VRSTAFF_DATA_DIR:-D:/vrstaff-data} 做 bind mount
#   - 后端用同名环境变量派生出它的路径(app/config.py::VRSTAFF_DATA_DIR)
# 两边同源 —— 只改一边就是分裂脑(容器写一处、后端读另一处)。
#
# ⚠️ 这个盘必须是**稳定的本地盘**。实测放在会复位的 USB 外接盘上时:
#   容器里的数据库陷入无限重启循环(当时是 Milvus, 一晚 750 次)
#   + 后端读模型权重挂死,
#   所有 except 降级分支都成了死代码。详见 docker/docker-compose.yml 头部注释。

# 决定最终的数据根。优先级: 外部环境变量 > backend/.env > 默认值。
# ⚠️ 必须与后端(pydantic-settings)的优先级一致(那边是 os.environ > .env):
#    两边规则不一致 = compose 按 .env 挂载、后端按环境变量读 → 分裂脑。
resolve_data_dir() {
    local from_env="${VRSTAFF_DATA_DIR:-}"
    if [ -n "$from_env" ]; then
        printf '%s' "$from_env"
        return 0
    fi
    local from_file=""
    if [ -f "$ROOT/backend/.env" ]; then
        from_file=$(grep -E '^[[:space:]]*VRSTAFF_DATA_DIR=' "$ROOT/backend/.env" 2>/dev/null \
            | head -n 1 | cut -d= -f2- | tr -d '\r\n' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    fi
    if [ -n "$from_file" ]; then
        printf '%s' "$from_file"
        return 0
    fi
    printf '%s' "D:/vrstaff-data"
}

# 用独立变量存一份"已定案"的值: 下面 ensure_env_file 会 `source backend/.env`,
# 那会把 .env 里的同名键写进 VRSTAFF_DATA_DIR —— 优先级必须由本函数说了算,
# 不能被 source 覆盖掉(否则又和后端不一致了)。
_VRSTAFF_DATA_DIR_RESOLVED="$(resolve_data_dir)"
VRSTAFF_DATA_DIR="$_VRSTAFF_DATA_DIR_RESOLVED"
export VRSTAFF_DATA_DIR

# ---------- Docker 镜像预拉取（绕过 credential helper 问题）----------
# 问题: Git Bash 调用 docker.exe 拉镜像时，docker-credential-desktop
#   可能不在有效 PATH 中，导致公共镜像拉取失败。
# 解决: 预拉取镜像时用临时 DOCKER_CONFIG（不含 credsStore），
#   compose up 时用正常配置（compose 插件可用），镜像已在本地不需要拉取。
pull_image_if_needed() {
    local image="$1"
    if docker images "$image" --format "{{.Repository}}:{{.Tag}}" 2>/dev/null | grep -q "^${image}$"; then
        return 0
    fi
    # 生成去掉 credsStore 的 Docker 配置（避免 credential helper 问题）
    # 注意: 同时去掉 currentContext —— context 元数据在 ~/.docker/contexts/
    # 里，临时目录没有它，带 currentContext 会导致 "context not found"。
    # 去掉后 docker 走默认 context（Docker Desktop 命名管道），本机可用。
    local tmp_config="$RUN_DIR/docker_pull"
    mkdir -p "$tmp_config"
    python -c "
import json, os
try:
    cfg = json.load(open(os.path.expanduser('~/.docker/config.json'), encoding='utf-8'))
except: cfg = {'auths': {}}
cfg.pop('credsStore', None)
cfg.pop('currentContext', None)
json.dump(cfg, open('$tmp_config/config.json', 'w'), indent=2)
" 2>/dev/null || echo '{"auths":{}}' > "$tmp_config/config.json"
    # 大镜像网络易中断，自动重试（已下载的层有缓存，重试更快）
    local attempt=1 max=3
    while [ $attempt -le $max ]; do
        info "拉取镜像 $image（第 ${attempt}/${max} 次，大镜像可能较慢）..."
        if DOCKER_CONFIG="$tmp_config" docker pull "$image"; then
            rm -rf "$tmp_config"
            return 0
        fi
        warn "拉取中断（网络波动？已完成的层有缓存，重试更快）"
        attempt=$((attempt + 1))
        sleep 3
    done
    rm -rf "$tmp_config"
    # 最终确认镜像是否存在（有时 pull 报错但镜像实际已完整）
    if docker images "$image" --format "{{.Repository}}:{{.Tag}}" 2>/dev/null | grep -q "^${image}$"; then
        return 0
    fi
    err "镜像拉取失败: $image（已重试 ${max} 次）"
    err "请手动重试: docker pull $image"
    return 1
}

RUN_DIR="$ROOT/.run"          # PID 文件目录
LOG_DIR="$ROOT/logs"          # 日志目录
mkdir -p "$RUN_DIR" "$LOG_DIR"

NEO4J_CONTAINER="vrstaff-neo4j"
BACKEND_PORT=18000   # 8000 在 Windows/WSL2 上被 socket 权限锁，改高位端口
# ⚠️ 前端端口：3000 落在 Windows 的**排除端口区间**里（Docker Desktop / HNS 保留
#   2942-3041，IPv4 + IPv6 都占）⇒ bind 直接 EACCES: permission denied ::1:3000
#   ⇒ Vite 起不来 ⇒ 本脚本在前端这一步 exit 1（2026-11-24 实测；同 BACKEND_PORT 8000 那类坑）。
#   所以默认改成 3100（区间外），并且**可配置**：FRONTEND_PORT=xxxx ./start.sh start
#   （frontend/vite.config.ts 读同一个环境变量 ⇒ 端口只有一个真相源）。
FRONTEND_PORT=${FRONTEND_PORT:-3100}
export FRONTEND_PORT

# ---------- PostgreSQL（业务库 + 向量库 + checkpointer）----------
# ⚠️ 切片 5 起三者合并到**一个** PostgreSQL 实例（pgvector 镜像）。
#    旧的 Milvus 那一大段（容器 / named volume / 内嵌 etcd 自愈 / ops 脚本）
#    已随向量库退役整体删除 —— 它服务的"内嵌 etcd 在坏盘上起来就退 ⇒
#    restart:unless-stopped 无限重启"故障链，在 PG 上整体不存在。
POSTGRES_CONTAINER="${VRSTAFF_POSTGRES_CONTAINER:-vrstaff-postgres}"
POSTGRES_IMAGE="docker.m.daocloud.io/pgvector/pgvector:pg17"
# 宿主端口（compose 里 postgres 服务映射 15432:5432）
POSTGRES_HOST_PORT="${VRSTAFF_POSTGRES_HOST_PORT:-15432}"

# ---------- 颜色输出 ----------
CYAN='\033[0;36m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
info() { echo -e "${CYAN}[INFO]${NC} $1"; }
ok()   { echo -e "${GREEN}[ OK ]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
err()  { echo -e "${RED}[FAIL]${NC} $1"; }

# ---------- 工具函数 ----------

# docker compose v2 优先，回退 v1
compose() {
    local compose_file
    # MSYS 把 /c/... 传给 Windows 原生 docker.exe 时会拼成 C:\c\...，
    # 用 cygpath 转换成 C:/... 形式的原生 Windows 路径
    compose_file="$(cygpath -w "$ROOT/docker/docker-compose.yml")"
    if docker compose version >/dev/null 2>&1; then
        docker compose -f "$compose_file" "$@"
    else
        docker-compose -f "$compose_file" "$@"
    fi
}

# 读取 venv 里的 python（Windows 与 Linux 路径不同）
venv_python() {
    if [ -f "$ROOT/backend/.venv/Scripts/python.exe" ]; then
        echo "$ROOT/backend/.venv/Scripts/python.exe"
    elif [ -f "$ROOT/backend/.venv/bin/python" ]; then
        echo "$ROOT/backend/.venv/bin/python"
    else
        echo ""
    fi
}

# 杀掉 PID 文件对应的进程（Windows 下用 taskkill 杀整棵进程树，避免残留子进程）
kill_pid() {
    local pidfile="$1"
    [ -f "$pidfile" ] || return 0
    local pid
    pid=$(cat "$pidfile" 2>/dev/null || true)
    if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
        if command -v taskkill >/dev/null 2>&1; then
            # Git Bash 里 // 前缀防止 MSYS 把 /PID 当路径转换
            taskkill //F //T //PID "$pid" >/dev/null 2>&1 || kill "$pid" 2>/dev/null || true
        else
            kill "$pid" 2>/dev/null || true
        fi
    fi
    rm -f "$pidfile"
}

# 静默检查 URL 是否可达(只看 curl 退出码, 不看状态码)。
# ⚠️ 2026-11-05 审查: 平台分支的规则只写一处 —— curl_quiet **委托** http_code,
#   不再自己持有第二份 `-o NUL | -o /dev/null` 分支。
#   (Git Bash 下 curl 的 `-o /dev/null` 会 exit 23, Windows 才用 `-o NUL`;
#    而 Linux 上 `-o NUL` 会真的落一个名为 NUL 的垃圾文件 —— 当初踩的坑
#    是 curl 的 -o **参数**, 不是 shell 重定向: `> /dev/null` 两边都成立。)
#   副作用: 超时从 2s 放宽到 http_code 的 5s —— 等待轮询场景无感知。
curl_quiet() {
    http_code "$1" > /dev/null
}

# 等待某个 URL 返回 2xx/3xx
wait_http() {
    local url="$1" name="$2" timeout="${3:-60}"
    local i=0
    while [ $i -lt $timeout ]; do
        if curl_quiet "$url"; then
            return 0
        fi
        sleep 1
        i=$((i + 1))
    done
    return 1
}

# 取 HTTP 状态码 (连不上时输出空串)。
# ⚠️ 不能用 curl -f: -f 遇 4xx/5xx 会返回非零 ⇒ "依赖降级(503)"会被
#   当成"服务没起来", 于是"活着但降级"和"死了"长得一模一样 ——
#   而这两者的处置完全不同(前者继续跑并提示, 后者该退出报错)。
http_code() {
    # ⚠️ 不能用 curl -f: -f 遇 4xx/5xx 会返回非零 ⇒ "依赖降级(503)"会被
    #   当成"服务没起来", 于是"活着但降级"和"死了"长得一模一样 ——
    #   而这两者的处置完全不同(前者继续跑并提示, 后者该退出报错)。
    #   ⚠️ 输出目标要**分平台**, 且本函数必须**自包含**(行为级守卫
    #     TestStartReadinessBehavior 只抽取本函数到探针脚本里执行 ——
    #     引用别的 helper 会让探针里它变成未定义函数, 平台分支必须留在这):
    #     Git Bash 下 curl 的 `-o /dev/null` 会 exit 23 (write error), 用 NUL;
    #     Linux/macOS 上 `-o NUL` 会真的落一个名为 NUL 的文件。$MSYSTEM 区分。
    #   (CI 的 ubuntu-latest 也会跑这组行为级守卫 —— 见
    #    tests/test_health_semantics_guard.py::TestStartScriptReadinessBehavior)
    if [ -n "${MSYSTEM:-}" ]; then
        curl -s -o NUL -m 5 -w '%{http_code}' "$1" 2>/dev/null
    else
        curl -s -o /dev/null -m 5 -w '%{http_code}' "$1" 2>/dev/null
    fi
}

# 等待后端**就绪**。判据 = HTTP 200 且 body.status == "healthy"。
# ⚠️ 2026-10-22 (批次 7-G, E-9): 依赖降级时 /api/health 回 **503**,
#   而此前 wait_http 只看 curl 退出码 —— curl 不带 -f 时**任何状态码
#   都返回 0**, 于是依赖全挂时也照打"后端就绪" ⇒ 谎报。
#   现在: 503 = 起来了但依赖不全 ⇒ 打警告并**继续启动**(用户拍板)。
# 返回码: 0 = 健康就绪 / 2 = 已起来但依赖降级 / 1 = 超时未就绪。
wait_backend_ready() {
    local url="$1" timeout="${2:-60}"
    local i=0 code body
    while [ $i -lt $timeout ]; do
        code="$(http_code "$url")"
        if [ "$code" = "200" ]; then
            # tr -d ' \n': 去掉 JSON 里的空格, 免得匹配不上带空格的排版
            body="$(curl -s -m 5 "$url" 2>/dev/null | tr -d ' \n')"
            case "$body" in
                *'"status":"healthy"'*) return 0 ;;
                *)
                    warn "后端已响应但依赖降级 (body=$body) —— 继续启动"
                    return 2
                    ;;
            esac
        elif [ "$code" = "503" ]; then
            warn "后端已响应但依赖降级 (HTTP 503) —— 继续启动"
            return 2
        fi
        sleep 1
        i=$((i + 1))
    done
    return 1
}

# ---------- 各启动步骤 ----------

check_env_tools() {
    info "检查环境依赖..."
    local missing=0
    command -v docker >/dev/null 2>&1 || { err "未找到 docker，请先安装 Docker Desktop"; missing=1; }
    command -v python >/dev/null 2>&1 \
        || command -v python3 >/dev/null 2>&1 \
        || command -v python.exe >/dev/null 2>&1 \
        || { err "未找到 python，请先安装 Python 3.11+"; missing=1; }
    command -v npm    >/dev/null 2>&1 || { err "未找到 npm，请先安装 Node.js 18+"; missing=1; }
    command -v curl   >/dev/null 2>&1 || { err "未找到 curl"; missing=1; }
    # Docker Desktop 装了但没启动的情况（Windows 常见）
    if ! docker info >/dev/null 2>&1; then
        err "Docker 守护进程未运行，请先启动 Docker Desktop 后重试"
        exit 1
    fi
    ok "docker / python / npm / curl 就绪"
}

ensure_env_file() {
    if [ ! -f "$ROOT/backend/.env" ]; then
        cp "$ROOT/backend/.env.example" "$ROOT/backend/.env"
        warn "已从 .env.example 生成 backend/.env"
    fi

    # ⚠️ JWT_SECRET_KEY: 缺省 → 后端**启动期 fail-fast 拒绝启动**
    #   (app/main.py::_get_secret_key 校验, 空值/占位符/短于 32 字节都拒绝)。
    #   此前 .env.example 里根本没有这个键, 于是"照着模板抄一份"的新机
    #   **一定起不来**, 而报错信息指向"密钥没配", 不会指向"模板里漏了这个键"。
    #   处置: 首次生成 .env 时自动填一个随机值 —— 密钥由机器生成, 不由人编。
    #   ⚠️ 只在**为空**时写; 已有值绝不覆盖(否则重启一次换一次密钥,
    #   所有人已签发的 token 全部失效)。
    local _jwt_secret
    _jwt_secret=$(grep -E '^[[:space:]]*JWT_SECRET_KEY=' "$ROOT/backend/.env" 2>/dev/null \
        | head -n 1 | cut -d= -f2- | tr -d '\r\n' \
        | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    if [ -z "$_jwt_secret" ]; then
        # ⚠️ 解释器名: macOS/Linux 常常只有 `python3` 没有 `python`
        #   ⇒ 写死 `python` 会静默拿不到随机值/写不进去（guard: test_env_example_bootstrap_guard）。
        local _py_cmd=""
        if command -v python3 >/dev/null 2>&1; then
            _py_cmd="python3"
        elif command -v python >/dev/null 2>&1; then
            _py_cmd="python"
        fi
        _jwt_secret=$("$_py_cmd" -c "import secrets; print(secrets.token_hex(32))" 2>/dev/null || true)
        if [ -z "$_jwt_secret" ]; then
            _jwt_secret=$(od -An -tx1 -N32 /dev/urandom 2>/dev/null | tr -d ' \n' || true)
        fi
        if [ -n "$_jwt_secret" ]; then
            # 用 python 改写而不是 sed: .env 可能是 CRLF, 且 sed 的转义在
            # Git Bash 与 Linux 上行为不一致 —— 这里要的是"改一行"这件事稳定。
            "$_py_cmd" - "$ROOT/backend/.env" "$_jwt_secret" <<'PY' 2>/dev/null || true
import io
import re
import sys

path, secret = sys.argv[1], sys.argv[2]
with io.open(path, "r", encoding="utf-8") as handle:
    text = handle.read()
text = re.sub(r"(?m)^JWT_SECRET_KEY=.*$", "JWT_SECRET_KEY=" + secret, text, count=1)
with io.open(path, "w", encoding="utf-8", newline="") as handle:
    handle.write(text)
PY
            ok "已生成 JWT_SECRET_KEY（随机 64 位十六进制）"
        else
            warn "无法自动生成 JWT_SECRET_KEY —— 请手动填写（长度 ≥ 32 字节），否则后端会拒绝启动"
        fi
    fi

    # 加载 .env（脚本内读取 Neo4j 连接信息用）
    set -a; # shellcheck disable=SC1091
    source "$ROOT/backend/.env" 2>/dev/null || true
    set +a

    # ⚠️ 把数据根恢复成 resolve_data_dir 定案的值:
    #   上面 source .env 会把 .env 里的 VRSTAFF_DATA_DIR 写进来,
    #   而优先级是"外部环境变量 > .env" —— .env 不能反过来盖掉外部设置。
    #   (与后端 pydantic-settings 的 os.environ > .env 保持一致)
    if [ -n "${_VRSTAFF_DATA_DIR_RESOLVED:-}" ]; then
        VRSTAFF_DATA_DIR="$_VRSTAFF_DATA_DIR_RESOLVED"
        export VRSTAFF_DATA_DIR
    fi

    # 提醒填写真实 API Key（不阻断——健康检查/闲聊以外的功能才需要 LLM）
    #
    # ⚠️ 必须检查**应用真正会用的那个 key**:
    #   app/config.py 的 LLM_API_KEY 留空时才回落到 DEEPSEEK_API_KEY,
    #   而 LLM_PROVIDER 默认是 minimax。所以只盯 DEEPSEEK_API_KEY 会误报 ——
    #   实测: LLM_API_KEY 已配好(minimax/MiniMax-M3), DEEPSEEK_API_KEY 仍是占位符,
    #   脚本照样报"对话功能不可用", 而对话其实完全正常。
    #   误报的代价: 让人以为配置坏了, 去反复改一个根本不会被读到的键。
    local llm_key="${LLM_API_KEY:-}"
    if [ -z "$llm_key" ]; then
        llm_key="${DEEPSEEK_API_KEY:-}"
    fi
    if [ -z "$llm_key" ] || printf '%s' "$llm_key" | grep -qE 'your-.*-here|^sk-your'; then
        warn "LLM_API_KEY 与 DEEPSEEK_API_KEY 都没有真实值（当前 provider=${LLM_PROVIDER:-minimax}）"
        warn "  → 对话功能不可用。请在 backend/.env 里填入真实 Key（LLM_API_KEY 优先）"
    fi
}

start_neo4j() {
    info "启动 Neo4j 容器..."
    pull_image_if_needed "docker.m.daocloud.io/library/neo4j:5.25-community" || exit 1
    if ! compose up -d neo4j; then
        err "docker compose up 失败。可能原因:"
        err "  1. Docker Desktop 未运行 → 启动 Docker Desktop 后重试"
        err "  2. 镜像拉取失败 → 检查网络或手动执行: docker pull docker.m.daocloud.io/library/neo4j:5.25-community"
        err "  3. credential helper 缺失 → 已自动修复 PATH，如仍失败请重启 Docker Desktop"
        exit 1
    fi

    info "等待 Neo4j 健康检查通过（首次拉取镜像可能较慢）..."
    local i=0
    while [ $i -lt 120 ]; do
        # 先检查容器是否存在（不存在说明启动失败）
        if ! docker inspect "$NEO4J_CONTAINER" >/dev/null 2>&1; then
            err "容器 $NEO4J_CONTAINER 不存在，启动失败"
            err "查看错误: docker compose -f docker/docker-compose.yml up neo4j"
            exit 1
        fi
        local status
        status=$(docker inspect --format='{{.State.Health.Status}}' "$NEO4J_CONTAINER" 2>/dev/null || echo "starting")
        if [ "$status" = "healthy" ]; then
            ok "Neo4j 就绪 → http://localhost:27474 (凭据见 docker/.env, 不再内嵌字面密码)"
            return 0
        fi
        if [ $((i % 10)) -eq 0 ] && [ $i -gt 0 ]; then
            info "  ...仍在等待 Neo4j（当前状态: $status，已等 ${i}s）"
        fi
        sleep 1
        i=$((i + 1))
    done
    err "Neo4j 健康检查超时，查看日志: docker logs $NEO4J_CONTAINER"
    exit 1
}

# 下载 bge-m3 + bge-reranker 模型（首次需要 ~4.5GB，从 ModelScope）
download_models_if_needed() {
    local model_dir="$ROOT/models"
    if [ -f "$model_dir/bge-m3/config.json" ] && [ -f "$model_dir/bge-reranker-v2-m3/config.json" ]; then
        ok "模型已就绪: $model_dir"
        return 0
    fi

    local PY
    PY="$(venv_python)"
    if [ -z "$PY" ]; then
        err "venv 未创建，无法下载模型。请先运行 ./start.sh（会自动创建 venv）"
        exit 1
    fi

    info "下载向量化模型（bge-m3 + bge-reranker，首次约 4.5GB，从 ModelScope）..."
    info "如果网络较慢，可手动运行: (cd backend && python scripts/download_models.py)"
    (cd "$ROOT/backend" && exec "$PY" scripts/download_models.py) || {
        err "模型下载失败，请检查网络或手动从 ModelScope 下载到 models/ 目录"
        exit 1
    }
    ok "模型下载完成"
}

# ============================================================
# PostgreSQL — 业务库 + 向量库 + checkpointer（切片 5 起三者同库）
# ============================================================
# 为什么以前有"Milvus 自愈"那一大段, 现在没有了:
#   → 旧自愈针对的是一条具体故障链: Milvus 内嵌 etcd 的 WAL / rocksdb
#     在**坏盘**上"起来就退 ⇒ ExitCode=0 ⇒ restart:unless-stopped 无限重启"
#     (实测一晚 750 次), 而 healthcheck 只认进程退出 ⇒ 永远不报 unhealthy。
#   → Milvus 退役后这条链**整体消失**: PG 的 WAL 刷盘失败会明确报错退出,
#     不会"静默正常收工"。
#   ⇒ 这里只保留三件事: 起容器 / 等健康 / 跑迁移。
start_postgres() {
    info "启动 PostgreSQL（业务库 + 向量库 + checkpointer）..."
    pull_image_if_needed "$POSTGRES_IMAGE" || exit 1

    if ! compose up -d postgres; then
        err "docker compose up postgres 失败。可能原因:"
        err "  1. Docker Desktop 未运行 → 启动 Docker Desktop 后重试"
        err "  2. 镜像拉取失败 → 检查网络或手动: docker pull $POSTGRES_IMAGE"
        err "  3. 端口 $POSTGRES_HOST_PORT 被占用"
        exit 1
    fi

    info "等待 PostgreSQL 健康检查（首次启动要初始化数据目录，约 10-30 秒）..."
    local i=0
    while [ $i -lt 90 ]; do
        if ! docker inspect "$POSTGRES_CONTAINER" >/dev/null 2>&1; then
            err "容器 $POSTGRES_CONTAINER 不存在，启动失败"
            err "查看错误: docker compose -f docker/docker-compose.yml logs postgres"
            exit 1
        fi
        local status
        status=$(docker inspect --format='{{.State.Health.Status}}' "$POSTGRES_CONTAINER" 2>/dev/null || echo "starting")
        if [ "$status" = "healthy" ]; then
            ok "PostgreSQL 就绪 → localhost:$POSTGRES_HOST_PORT"
            return 0
        fi
        if [ $((i % 10)) -eq 0 ] && [ $i -gt 0 ]; then
            info "  ...仍在等待 PostgreSQL（当前状态: $status，已等 ${i}s）"
        fi
        sleep 1
        i=$((i + 1))
    done
    err "PostgreSQL 健康检查超时"
    err "查看错误: docker compose -f docker/docker-compose.yml logs postgres"
    err "⚠️ 若数据根所在盘不稳定(USB 外接盘会复位), PG 会反复重启 —— 换到稳定本地盘"
    exit 1
}

# ⭐ 跑 Alembic 迁移 —— schema 的**唯一真相源**。
#   为什么必须有这一步: 切片 5.3 把业务表的 DDL 从代码里搬进了 Alembic,
#   所以**新库**与**旧库升级**都必须先跑迁移, 否则后端起来就报
#   "relation \"xxx\" does not exist"。
#   ⚠️ 迁移只做 DDL, 业务读写仍是裸 SQL（边界见 docs/architecture.md）。
run_migrations() {
    local PY
    PY="$(venv_python)"
    if [ -z "$PY" ]; then
        err "venv 未创建，无法跑数据库迁移"
        exit 1
    fi
    info "应用数据库迁移（Alembic）..."
    (cd "$ROOT/backend" && "$PY" -m alembic upgrade head) || {
        err "数据库迁移失败 —— 后端起来会报 relation does not exist"
        exit 1
    }
    ok "数据库迁移已应用"
}
# docker stop 之后 unless-stopped 不会自动拉起它(手动停的不算异常退出),
# 所以这一条就够, 不用去改 restart 策略。
ensure_backend_venv() {
    local PY
    PY="$(venv_python)"
    if [ -z "$PY" ]; then
        info "创建 Python 虚拟环境 backend/.venv ..."
        (cd "$ROOT/backend" && python -m venv .venv) || { err "创建 venv 失败"; exit 1; }
        PY="$(venv_python)"
    fi

    # Windows + Git Bash: 把 venv python 和 requirements 路径转成原生 Windows 路径，
    # 否则 MSYS 把 /c/... 转成 C:\c\... 给原生 pip.exe，会找不到文件。
    local PY_WIN REQ_FILE_WIN
    PY_WIN="$(cygpath -w "$PY")"
    REQ_FILE_WIN="$(cygpath -w "$ROOT/backend/requirements.txt")"

    # 依赖是否已装：判据是 "requirements.txt 的安装戳"（2026-10-22, E-5），
    # 而不是 `import fastapi, langgraph`。
    # ⚠️ 旧判据只看**两个包**：requirements.txt 里新增任何依赖，它依然判"已装"
    #    → 永远不装 → 运行期 ImportError，而报错点离根因（清单变了）很远。
    #    本仓正在新增依赖（langchain-core / aiosqlite / numpy / langchain-anthropic），
    #    这条判据正好会踩中。
    local CHECK_REQ_WIN STAMP_WIN
    CHECK_REQ_WIN="$(cygpath -w "$ROOT/backend/scripts/dev/check_requirements.py")"
    STAMP_WIN="$(cygpath -w "$ROOT/backend/.venv/.requirements.sha256")"

    if ! "$PY_WIN" "$CHECK_REQ_WIN" --requirements "$REQ_FILE_WIN" --stamp "$STAMP_WIN"; then
        info "安装后端依赖（首次安装较慢，包含 chromadb/langgraph/rank_bm25 等库）..."
        # 默认用清华源（国内快），如需官方源设 PIP_INDEX_URL 环境变量覆盖
        local pip_index="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
        if ! "$PY_WIN" -m pip install --quiet -i "$pip_index" -r "$REQ_FILE_WIN"; then
            # ⚠️ 装不上不一定要命：离线机器上"清单变了但环境其实够用"是常态。
            #    只要基础导入还正常就放行（并明确告警），否则直接退出 ——
            #    放行时**不写戳**，下次启动仍会重试安装，不会把问题永久盖住。
            if "$PY_WIN" -c "import fastapi, langgraph" >/dev/null 2>&1; then
                warn "依赖安装失败，但基础导入正常 —— 继续启动（新增依赖可能缺失，运行期才会报错）"
                warn "  修法: cd backend && .venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple"
            else
                err "依赖安装失败，请检查网络或手动执行: cd backend && .venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple"
                exit 1
            fi
        else
            "$PY_WIN" "$CHECK_REQ_WIN" --requirements "$REQ_FILE_WIN" --stamp "$STAMP_WIN" --write-stamp \
                || warn "依赖安装戳写入失败（下次启动会重装依赖，不影响本次运行）"
        fi
    fi
    ok "后端 Python 环境就绪"
}

# L1 工业数据底座种子（设备台账 / 测点 / 报警 / 工单 / 运行态；幂等）
seed_equipment_ops_data() {
    local PY
    PY="$(venv_python)"
    if [ -z "$PY" ]; then
        warn "venv 未创建，跳过设备运维数据种子"
        return 0
    fi
    info "写入设备运维 L1 数据（equipment_ops；幂等）..."
    if (cd "$ROOT/backend" && "$PY" scripts/seed_equipment_ops.py); then
        ok "设备运维数据种子完成"
    else
        warn "设备运维数据种子失败 —— 工业数据查询与演示可能不可用"
    fi
}

# 检查 Neo4j 里是否已有数据，没有才执行种子导入
seed_if_needed() {
    local force="${1:-false}"
    local PY
    PY="$(venv_python)"

    if [ "$force" != "true" ]; then
        info "检查知识图谱是否已导入数据..."
        local count
        # MSYS bash cannot pipe a heredoc through command substitution, so
        # the count-check Python lives in scripts/check_neo4j_count.py.
        count=$("$PY" "$ROOT/backend/scripts/check_neo4j_count.py" 2>/dev/null)
        if [ -z "$count" ]; then
            count=-1
        fi
        if [ "$count" != "0" ] && [ "$count" != "-1" ]; then
            ok "知识图谱已有 $count 个节点，跳过种子导入（强制重导: ./start.sh seed）"
            seed_equipment_ops_data
            return 0
        fi
    fi

    info "导入知识图谱 + 向量数据..."
    if (cd "$ROOT/backend" && "$PY" -m data.seed_data); then
        ok "数据导入完成"
        seed_equipment_ops_data
    else
        # ⚠️ 2026-11-06 (8-AH): seed 退出码 1 现在区分两种失败 —— 模块崩了 或
        #   向量路未建成(faqs 回读不等, 8-AG §210 的显式报错出口)。两种都
        #   "warn 但继续启动"(运行时 BM25 降级哲学不变), 但必须说真话。
        warn "数据导入未完全成功 —— 检索可能降级或不可用 (详见上方 [seed] 日志)"
        warn "后端/前端仍会继续启动；修复后强制重导: ./start.sh seed"
        seed_equipment_ops_data
    fi
}

start_backend() {
    if curl_quiet "http://localhost:$BACKEND_PORT/api/health"; then
        warn "端口 $BACKEND_PORT 已有服务在运行，跳过后端启动"
        return 0
    fi

    local PY
    PY="$(venv_python)"
    info "启动后端 FastAPI (端口 $BACKEND_PORT)..."
    # PYTHONIOENCODING=utf-8 兜底: 防止 print() 里的 unicode 字符 (✓ ✗ ⚠ 等)
    # 在 Windows GBK 控制台触发 UnicodeEncodeError 把真正的启动错误信息淹没
    (cd "$ROOT/backend" && PYTHONIOENCODING=utf-8 exec "$PY" -m uvicorn app.main:app \
        --host 0.0.0.0 --port $BACKEND_PORT) \
        > "$LOG_DIR/backend.log" 2>&1 &
    echo $! > "$RUN_DIR/backend.pid"

    info "等待后端健康检查..."
    # ⭐ 判据 = 200 且 body.status == healthy; 降级(503)打警告但继续启动
    #   (2026-10-22 批次 7-G, E-9: 依赖降级不再被当成"就绪")
    local rc=0
    wait_backend_ready "http://localhost:$BACKEND_PORT/api/health" 60 || rc=$?
    if [ "$rc" -eq 0 ]; then
        ok "后端就绪 → http://localhost:$BACKEND_PORT/api/health"
    elif [ "$rc" -eq 2 ]; then
        warn "后端已启动但依赖降级 → http://localhost:$BACKEND_PORT/api/health"
        warn "图谱/向量检索将不可用, 其他功能（对话/文档/首页）正常"
    else
        err "后端启动超时，最近日志："
        tail -n 20 "$LOG_DIR/backend.log" || true
        exit 1
    fi
}

start_frontend() {
    if curl_quiet "http://localhost:$FRONTEND_PORT"; then
        warn "端口 $FRONTEND_PORT 已有服务在运行，跳过前端启动"
        return 0
    fi

    if [ ! -d "$ROOT/frontend/node_modules" ]; then
        info "安装前端依赖 npm install ..."
        (cd "$ROOT/frontend" && npm install) || { err "npm install 失败"; exit 1; }
    fi

    info "启动前端 Vite 开发服务器 (端口 $FRONTEND_PORT)..."
    (cd "$ROOT/frontend" && exec npm run dev) > "$LOG_DIR/frontend.log" 2>&1 &
    echo $! > "$RUN_DIR/frontend.pid"

    if wait_http "http://localhost:$FRONTEND_PORT" 60; then
        ok "前端就绪 → http://localhost:$FRONTEND_PORT"
    else
        err "前端启动超时，最近日志："
        tail -n 20 "$LOG_DIR/frontend.log" || true
        exit 1
    fi
}

# ---------- 子命令 ----------

cmd_start() {
    echo "=============================================="
    echo "  VRstaff 企业智能员工 — 一键启动 (dev 分支)"
    echo "=============================================="
    check_env_tools
    ensure_env_file
    start_neo4j
    start_postgres
    ensure_backend_venv
    download_models_if_needed
    # ⭐ 迁移必须在 seed / 起后端**之前**: 业务表的 DDL 归 Alembic 管,
    #    表没建出来的话, seed 与后端都会报 relation does not exist。
    run_migrations
    seed_if_needed false
    start_backend
    start_frontend

    echo ""
    echo "=============================================="
    ok "全部服务已启动！"
    echo "=============================================="
    echo "  前端对话界面:  http://localhost:$FRONTEND_PORT"
    echo "  后端 API:      http://localhost:$BACKEND_PORT/api/health"
    echo "  Neo4j 浏览器:  http://localhost:27474  (凭据见 docker/.env)"
    echo "  PostgreSQL:    localhost:$POSTGRES_HOST_PORT (业务库 + 向量库 + 会话记忆同库)"
    echo "  数据持久化:    $VRSTAFF_DATA_DIR\\{neo4j,postgres,models,sqlite,uploads}"
    echo ""
    echo "  查看日志:  ./start.sh logs backend | frontend"
    echo "  停止全部:  ./start.sh stop"
    echo "=============================================="
    echo ""

    # Ctrl+C 时清理后端/前端进程（Neo4j/PostgreSQL 容器保留，stop 时才停）
    trap 'echo ""; info "正在停止后端/前端..."; kill_pid "$RUN_DIR/backend.pid"; kill_pid "$RUN_DIR/frontend.pid"; ok "已停止"; exit 0' INT TERM

    info "按 Ctrl+C 停止后端与前端（Neo4j/PostgreSQL 容器保持运行）"
    wait
}

# ---------- 按端口兜底清理（孤儿进程） ----------
# ⚠️ 为什么需要: pid 文件记的是 npm 包装进程, 而真正的 vite 是它的子孙进程;
#   一旦 pid 文件被删/丢了(例如上次 start 被中途 kill), 那个 vite 就会**活下来**
#   ⇒ 下次 start 撞端口(2026-11-24 实测: stop 之后 3100 仍在监听 ⇒ 前端起不来)。
#   所以 stop 必须**按端口**再清一遍, 不依赖 pid 文件的父子关系。
kill_port() {
    local port="${1:-}"
    [ -n "$port" ] || return 0
    command -v netstat >/dev/null 2>&1 || return 0
    local pids
    pids=$(netstat -ano 2>/dev/null | grep -E "LISTENING" | grep -E "[:.]${port}[[:space:]]" | awk '{print $NF}' | sort -u)
    for p in $pids; do
        [ -n "$p" ] || continue
        if command -v taskkill >/dev/null 2>&1; then
            taskkill //F //T //PID "$p" >/dev/null 2>&1 || true
        else
            kill "$p" >/dev/null 2>&1 || true
        fi
    done
}

cmd_stop() {
    info "停止后端与前端..."
    kill_pid "$RUN_DIR/backend.pid"
    kill_pid "$RUN_DIR/frontend.pid"
    # 兜底: 按端口清孤儿 —— pid 文件记的是 npm 包装进程, 真正的 vite 是它的子孙;
    #   一旦 pid 文件被删/丢了(例如上次 start 被中途 kill), 那个 vite 会**活下来**
    #   ⇒ 下次 start 撞端口(2026-11-24 实测: stop 之后 3100 仍在监听 ⇒ 前端起不来)。
    kill_port "$BACKEND_PORT"
    kill_port "$FRONTEND_PORT"
    sleep 1
    # 第二遍: 端口释放有延迟, 且 kill_pid 可能只杀掉了包装进程 ⇒ 复查一次
    kill_port "$BACKEND_PORT"
    kill_port "$FRONTEND_PORT"
    sleep 1

    info "停止 Neo4j + PostgreSQL 容器..."
    compose stop neo4j postgres >/dev/null 2>&1 || true
    ok "全部已停止（数据卷保留，下次启动数据仍在）"
}

cmd_status() {
    echo "================ 运行状态 ================"
    # Neo4j
    local neo_status
    neo_status=$(docker inspect --format='{{.State.Health.Status}}' "$NEO4J_CONTAINER" 2>/dev/null || echo "未启动")
    echo "Neo4j   : $neo_status"

    # PostgreSQL（业务库 + 向量库 + 会话记忆同库 ⇒ 一个状态代表三者）
    local pg_status
    pg_status=$(docker inspect --format='{{.State.Health.Status}}' "$POSTGRES_CONTAINER" 2>/dev/null || echo "未启动")
    echo "Postgres: $pg_status (业务库 + 向量库 + checkpointer 同库)"

    # 后端 (区分"依赖健康"与"依赖降级": 2026-10-22 批次 7-G, E-9)
    local be_code
    be_code="$(http_code "http://localhost:$BACKEND_PORT/api/health")"
    case "$be_code" in
        200) echo "后端    : 运行中（依赖健康）→ http://localhost:$BACKEND_PORT" ;;
        503) echo "后端    : 运行中（依赖降级！）→ http://localhost:$BACKEND_PORT" ;;
        "")  echo "后端    : 未运行" ;;
        *)   echo "后端    : 有响应但状态异常 (HTTP $be_code)" ;;
    esac

    # 前端
    if curl_quiet "http://localhost:$FRONTEND_PORT"; then
        echo "前端    : 运行中 → http://localhost:$FRONTEND_PORT"
    else
        echo "前端    : 未运行"
    fi
    echo "=========================================="
}

cmd_logs() {
    local target="${1:-backend}"
    local logfile="$LOG_DIR/$target.log"
    if [ ! -f "$logfile" ]; then
        err "日志文件不存在: $logfile"
        exit 1
    fi
    info "跟踪 $target 日志（Ctrl+C 退出）..."
    tail -n 50 -f "$logfile"
}

cmd_seed() {
    check_env_tools
    ensure_env_file
    start_neo4j
    start_postgres
    ensure_backend_venv
    run_migrations
    seed_if_needed true
}

# ---------- 本体（旁路部署的 NVIDIA Auto Ontology）----------
# ⚠️ **刻意不在 cmd_start 里**：AO 全栈要拉 4.5GB 级镜像、还要 nvapi key，
#   把它塞进默认启动会让"没配本体的人"每次启动都多等几分钟并多占几个端口。
#   口径: 旁路 = 用才起。
# ⭐ 2026-12-11 起 AO 以**快照**形式收编进 monorepo（`vendor/auto-ontology`），
#   不再 clone 到仓库外。**旁路指的是"服务旁路"**（AO 自带 PG/前端/向量库，
#   VRstaff 只做 REST 代理），不是"代码在仓库外"。
#   ⚠️ 快照**没有上游 git 历史**；升级 = 重新下 tarball 覆盖（见 docker/ontology/README.md）。
#   ⚠️ 仍然可以用 `AO_DIR=/别处/auto-ontology ./start.sh ontology` 指到外部副本。
AO_DIR="${AO_DIR:-$ROOT/vendor/auto-ontology}"

# ---------- AO .env 弱默认值闸门 ----------
# ⚠️ 上游 `.env.example` 带着一串**公开的默认密钥/口令**（AUTH_SECRET、
#   AUTO_ONTOLOGY_ADMIN_PASSWORD、POSTGRES_PASSWORD、pgadmin 口令、nvapi 占位 key）。
#   `./start.sh ontology` 缺 `.env` 时会复制这个模板 —— 如果只告警不拦截，
#   人一忙直接回车，AO 就带着**人人可查的公开值**监听起来。
# ⇒ 本函数把这些键逐项列成"未替换"；`cmd_ontology` 拿到非空结果就**拒绝启动**。
#   ⚠️ 只输出**键名**，绝不回显键值（避免把用户刚填的真密钥打进日志/终端）。
# 返回码: 0 = 全部已替换; 1 = 仍有未替换项（stdout 每行一个键名）; 2 = 读不到 .env
ao_env_unreplaced_keys() {
    local env_file="$1"
    if [ ! -f "$env_file" ]; then
        return 2
    fi
    local -a unreplaced=()
    local key weak value k
    # (a) 已知弱默认值的键：空值也算"没填"；弱值按"整值相等"判
    while IFS='|' read -r key weak; do
        [ -z "$key" ] && continue
        value=$(grep -E "^[[:space:]]*${key}=" "$env_file" 2>/dev/null | tail -n 1 \
            | cut -d= -f2- | tr -d '\r' \
            | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' \
                  -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")
        if [ -z "$value" ]; then
            unreplaced+=("$key")
            continue
        fi
        for weak in $weak; do
            if [ "$value" = "$weak" ]; then
                unreplaced+=("$key")
                break
            fi
        done
    done <<'AO_WEAK_KEYS'
AUTH_SECRET|myverylongsecret123 change-me
AUTO_ONTOLOGY_ADMIN_PASSWORD|autoontologypassword123 change-me
POSTGRES_PASSWORD|change-me postgres password
PGADMIN_PASSWORD|change-me
AO_WEAK_KEYS

    # (b) 任意 *_API_KEY 仍是占位形状（nvapi-your-api-key-here / your-... / change-me）
    while IFS= read -r k; do
        [ -z "$k" ] && continue
        unreplaced+=("$k")
    done <<EOF
$(grep -E '^[[:space:]]*[A-Z0-9_]+_API_KEY=' "$env_file" 2>/dev/null \
    | tr -d "\"'\r" \
    | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' \
    | awk -F= '{ v=substr($0, index($0,"=")+1); if (v=="nvapi-your-api-key-here" || v ~ /^your-/ || v=="change-me") print $1 }')
EOF

    # (c) 占位连接串（模板里的 user:password@）
    if grep -qE '^[[:space:]]*CONNECTION_STRINGS=.*://user:password@' "$env_file" 2>/dev/null; then
        unreplaced+=("CONNECTION_STRINGS")
    fi

    if [ "${#unreplaced[@]}" -eq 0 ]; then
        return 0
    fi
    printf '%s\n' "${unreplaced[@]}" | sort -u
    return 1
}

cmd_ontology() {
    check_env_tools

    if [ ! -d "$AO_DIR" ]; then
        err "找不到 AO 目录: $AO_DIR"
        err "  · 仓库内快照应为 $ROOT/vendor/auto-ontology（monorepo 收编, 2026-12-11）"
        err "  · 若被误删: git checkout -- vendor/auto-ontology"
        err "  · 或用外部副本: AO_DIR=/你的/auto-ontology ./start.sh ontology"
        exit 1
    fi
    info "使用 AO 目录: $AO_DIR（快照，不自动更新 —— 升级由人决定）"

    if [ ! -f "$AO_DIR/.env" ]; then
        cp "$AO_DIR/.env.example" "$AO_DIR/.env" || {
            err "复制模板失败: $AO_DIR/.env.example → $AO_DIR/.env"
            exit 1
        }
        warn "已生成 $AO_DIR/.env —— 必须填这些才能起来:"
        warn "  DEFAULT_MODELS_API_KEY（NVIDIA nvapi key）"
        warn "  AUTH_SECRET / APP_URL / POSTGRES_* / CONNECTION_STRINGS"
        warn "  AUTO_ONTOLOGY_ADMIN_EMAIL / AUTO_ONTOLOGY_ADMIN_PASSWORD"
        warn "  AUTO_ONTOLOGY_MCP_PUBLIC_URL"
        warn "⚠️ 端口冲突: VRstaff 的 PG 在 15432 ⇒ 把 AO 的 POSTGRES_PORT 改成 15433"
        warn "（详见 docker/ontology/README.md）"
    fi

    # ⭐ 弱默认值闸门（只告警不拦截 = 等于没管）: 上游 .env.example 的
    #   AUTH_SECRET / AUTO_ONTOLOGY_ADMIN_PASSWORD 等是**公开值** ⇒
    #   未替换就 docker compose up -d = 用公开密钥把 AO 监听起来。
    local unreplaced
    if ! unreplaced=$(ao_env_unreplaced_keys "$AO_DIR/.env"); then
        err "拒绝启动 Auto Ontology: $AO_DIR/.env 里仍有未替换的上游公开默认值/占位凭证:"
        while IFS= read -r _ao_key; do
            [ -z "$_ao_key" ] && continue
            err "  · $_ao_key"
        done <<< "$unreplaced"
        err "⇒ 把这些键改成你自己的随机值/真实凭据后再运行 ./start.sh ontology"
        err "  · 随机值示例: openssl rand -hex 24"
        err "  · 不要带着上游公开默认值启动（模板值人人可查）"
        exit 1
    fi

    info "启动 Auto Ontology 全栈（前端 :3000 / API :3001 / ingestion :3002）..."
    (cd "$AO_DIR" && docker compose up -d) || {
        err "docker compose 启动失败（先看 $AO_DIR/.env 填全没有）"
        exit 1
    }

    info "AO 已起。接下来在 backend/.env 配:"
    info "  AO_BASE_URL=http://localhost:3001"
    info "  AO_API_TOKEN=<AO 里建的服务账号 API token>"
    info "  AO_USER_ID=<AO 用户 id，zones 那组端点要它>"
    info "然后重启后端进程（新路由只在重启后才有）"
    info "语义编译默认**关** —— 要出术语得在 AO 的 Settings 里打开，或 PUT /api/configurations/semantic-compilation"
}

cmd_help() {
    cat <<'EOF'
VRstaff 一键启动脚本 (dev 分支: PostgreSQL/pgvector + 本地 bge-m3)

用法: ./start.sh [命令]

命令:
  start          启动全部服务（默认，可省略）
  stop           停止全部服务（后端/前端进程 + Neo4j + PostgreSQL 容器）
  status         查看各服务运行状态
  logs <target>  跟踪日志，target = backend | frontend
  seed           强制重新导入知识图谱 + 向量数据
  ontology       ⭐ 启动旁路部署的本体（NVIDIA Auto Ontology，**不在默认启动里**）
  help           显示本帮助

首次运行说明:
  1. 需要 Docker Desktop、Python 3.11+、Node.js 18+
  2. 首次会在 backend/.env 生成配置，请填入 DEEPSEEK_API_KEY
  3. 首次安装依赖 + 加载 BGE-M3 模型（约 2GB），耗时较长属正常
  4. 数据持久化在 $VRSTAFF_DATA_DIR\{neo4j,postgres,models,sqlite,uploads}
     （换盘改这一个变量即可：VRSTAFF_DATA_DIR=C:/vrstaff-data，
       compose 的 bind mount 与后端的路径都由它派生，两边同源）

存储层（切片 5 起）:
  · 业务库 + 向量库(pgvector) + LangGraph 会话记忆(checkpointer) 同在一个 PostgreSQL
  · schema 的唯一真相源是 Alembic —— 启动时会自动跑 `alembic upgrade head`
  · 旧的 Milvus 容器与"内嵌 etcd 自愈"那一套已随向量库退役整体删除

本体（旁路部署，**可选**）:
  · 本体真相源在 Auto Ontology 自己的 PostgreSQL 里 —— VRstaff 不落库、无新表
  · AO 代码以**快照**收编在仓库内 `vendor/auto-ontology`（2026-12-11, 无上游 git 历史）
  · `./start.sh ontology` 用它 `docker compose up -d`；**不写进默认启动**，
    因为它要 4.5GB 镜像 + nvapi key
  · 缺 .env 会从模板复制；但**带着上游公开默认值/占位凭证就拒绝启动**（先逐项填全）
  · 升级 AO = 重新下 tarball 覆盖（见 docker/ontology/README.md）
  · 详见 docker/ontology/README.md
EOF
}

# ---------- 入口 ----------
case "${1:-start}" in
    start) cmd_start ;;
    stop)  cmd_stop ;;
    status) cmd_status ;;
    logs)  cmd_logs "${2:-backend}" ;;
    seed)  cmd_seed ;;
    ontology) cmd_ontology ;;
    help|--help|-h) cmd_help ;;
    *) err "未知命令: $1（查看帮助: ./start.sh help）"; exit 1 ;;
esac

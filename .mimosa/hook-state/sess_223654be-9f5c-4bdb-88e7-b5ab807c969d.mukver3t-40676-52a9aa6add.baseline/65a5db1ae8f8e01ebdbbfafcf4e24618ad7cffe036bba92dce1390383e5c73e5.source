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
FRONTEND_PORT=3000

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

# 静默检查 URL 是否返回 2xx。
# 注意: mingw curl + Git Bash 下 `curl -o /dev/null` 会失败（exit 23 write error），
# 必须用 -o NUL（Windows NUL 设备）才稳。
curl_quiet() {
    curl -s -o NUL -m 2 "$1"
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
    # 加载 .env（脚本内读取 Neo4j 连接信息用）
    set -a; # shellcheck disable=SC1091
    source "$ROOT/backend/.env" 2>/dev/null || true
    set +a

    # 提醒填写真实 API Key（不阻断——健康检查/闲聊以外的功能才需要 LLM）
    if grep -q "sk-your-api-key-here" "$ROOT/backend/.env" 2>/dev/null; then
        warn "DEEPSEEK_API_KEY 还是占位符！请在 backend/.env 中填入真实 Key，否则对话功能不可用"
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
            ok "Neo4j 就绪 → http://localhost:27474 (neo4j/password)"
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

# 启动 Milvus 向量数据库（dev 分支替代 ChromaDB+Infinity 方案）
start_milvus() {
    info "启动 Milvus 向量数据库..."
    pull_image_if_needed "docker.m.daocloud.io/milvusdb/milvus:v3.0.2" || exit 1
    if ! compose up -d milvus; then
        err "docker compose up milvus 失败。可能原因:"
        err "  1. Docker Desktop 未运行 → 启动 Docker Desktop 后重试"
        err "  2. 镜像拉取失败 → 检查网络或手动: docker pull docker.m.daocloud.io/milvusdb/milvus:v3.0.2"
        err "  3. 端口 19530/9091 被占用"
        exit 1
    fi

    info "等待 Milvus 健康检查（首次启动需初始化 etcd/数据目录，约 30-60 秒）..."
    local i=0
    while [ $i -lt 120 ]; do
        if ! docker inspect "vrstaff-milvus" >/dev/null 2>&1; then
            err "容器 vrstaff-milvus 不存在，启动失败"
            err "查看错误: docker compose -f docker/docker-compose.yml up milvus"
            exit 1
        fi
        local status
        status=$(docker inspect --format='{{.State.Health.Status}}' "vrstaff-milvus" 2>/dev/null || echo "starting")
        if [ "$status" = "healthy" ]; then
            ok "Milvus 就绪 → localhost:19530 (gRPC) / localhost:9091 (管理界面)"
            return 0
        fi
        if [ $((i % 10)) -eq 0 ] && [ $i -gt 0 ]; then
            info "  ...仍在等待 Milvus（当前状态: $status，已等 ${i}s）"
        fi
        sleep 1
        i=$((i + 1))
    done
    err "Milvus 健康检查超时，查看日志: docker logs vrstaff-milvus"
    exit 1
}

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

    # 依赖是否已装：用无缓存的方式探测一个关键包
    if ! "$PY_WIN" -c "import fastapi, langgraph" >/dev/null 2>&1; then
        info "安装后端依赖（首次安装较慢，包含 chromadb/langgraph/rank_bm25 等库）..."
        # 默认用清华源（国内快），如需官方源设 PIP_INDEX_URL 环境变量覆盖
        local pip_index="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
        "$PY_WIN" -m pip install --quiet -i "$pip_index" -r "$REQ_FILE_WIN" \
            || { err "依赖安装失败，请检查网络或手动执行: cd backend && .venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple"; exit 1; }
    fi
    ok "后端 Python 环境就绪"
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
            return 0
        fi
    fi

    info "导入知识图谱 + 向量数据..."
    if (cd "$ROOT/backend" && "$PY" -m data.seed_data); then
        ok "数据导入完成"
    else
        warn "数据导入失败（可能 data.seed_data 模块不存在）— 跳过，后端/前端仍会启动"
        warn "知识图谱与向量检索将不可用，其他功能（文档管理、对话、首页）正常"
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
    if wait_http "http://localhost:$BACKEND_PORT/api/health" 60; then
        ok "后端就绪 → http://localhost:$BACKEND_PORT/api/health"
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
    start_milvus
    ensure_backend_venv
    download_models_if_needed
    seed_if_needed false
    start_backend
    start_frontend

    echo ""
    echo "=============================================="
    ok "全部服务已启动！"
    echo "=============================================="
    echo "  前端对话界面:  http://localhost:$FRONTEND_PORT"
    echo "  后端 API:      http://localhost:$BACKEND_PORT/api/health"
    echo "  Neo4j 浏览器:  http://localhost:27474  (neo4j/password)"
    echo "  Milvus gRPC:   localhost:19530 (嵌入向量由本地 bge-m3/bge-reranker 计算后写入)"
    echo "  数据持久化:    D:\\vrstaff-data\\{neo4j,milvus,models,sqlite,uploads}"
    echo ""
    echo "  查看日志:  ./start.sh logs backend | frontend"
    echo "  停止全部:  ./start.sh stop"
    echo "=============================================="
    echo ""

    # Ctrl+C 时清理后端/前端进程（Neo4j/Milvus 容器保留，stop 时才停）
    trap 'echo ""; info "正在停止后端/前端..."; kill_pid "$RUN_DIR/backend.pid"; kill_pid "$RUN_DIR/frontend.pid"; ok "已停止"; exit 0' INT TERM

    info "按 Ctrl+C 停止后端与前端（Neo4j/Milvus 容器保持运行）"
    wait
}

cmd_stop() {
    info "停止后端与前端..."
    kill_pid "$RUN_DIR/backend.pid"
    kill_pid "$RUN_DIR/frontend.pid"

    info "停止 Neo4j + Milvus 容器..."
    compose stop neo4j milvus >/dev/null 2>&1 || true
    ok "全部已停止（数据卷保留，下次启动数据仍在）"
}

cmd_status() {
    echo "================ 运行状态 ================"
    # Neo4j
    local neo_status
    neo_status=$(docker inspect --format='{{.State.Health.Status}}' "$NEO4J_CONTAINER" 2>/dev/null || echo "未启动")
    echo "Neo4j   : $neo_status"

    # Milvus
    local mil_status
    mil_status=$(docker inspect --format='{{.State.Health.Status}}' "vrstaff-milvus" 2>/dev/null || echo "未启动")
    echo "Milvus  : $mil_status"

    # 后端
    if curl_quiet "http://localhost:$BACKEND_PORT/api/health"; then
        echo "后端    : 运行中 → http://localhost:$BACKEND_PORT"
    else
        echo "后端    : 未运行"
    fi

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
    start_milvus
    ensure_backend_venv
    seed_if_needed true
}

cmd_help() {
    cat <<'EOF'
VRstaff 一键启动脚本 (dev 分支: Milvus + 本地 bge-m3)

用法: ./start.sh [命令]

命令:
  start          启动全部服务（默认，可省略）
  stop           停止全部服务（后端/前端进程 + Neo4j + Milvus 容器）
  status         查看各服务运行状态
  logs <target>  跟踪日志，target = backend | frontend
  seed           强制重新导入知识图谱 + 向量数据
  help           显示本帮助

首次运行说明:
  1. 需要 Docker Desktop、Python 3.11+、Node.js 18+
  2. 首次会在 backend/.env 生成配置，请填入 DEEPSEEK_API_KEY
  3. 首次安装依赖 + 加载 BGE-M3 模型（约 2GB），耗时较长属正常
  4. 数据持久化在 D:\vrstaff-data\（neo4j/milvus/models/sqlite/uploads）
EOF
}

# ---------- 入口 ----------
case "${1:-start}" in
    start) cmd_start ;;
    stop)  cmd_stop ;;
    status) cmd_status ;;
    logs)  cmd_logs "${2:-backend}" ;;
    seed)  cmd_seed ;;
    help|--help|-h) cmd_help ;;
    *) err "未知命令: $1（查看帮助: ./start.sh help）"; exit 1 ;;
esac
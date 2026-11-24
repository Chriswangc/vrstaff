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
# 宿主侧所有运行时数据(Neo4j / Milvus / 模型 / SQLite / 上传 / 工作区)都在
# 这个根下:
#   - compose 用 ${VRSTAFF_DATA_DIR:-D:/vrstaff-data} 做 bind mount
#   - 后端用同名环境变量派生出 6 个路径(app/config.py::VRSTAFF_DATA_DIR)
# 两边同源 —— 只改一边就是分裂脑(容器写一处、后端读另一处)。
#
# ⚠️ 这个盘必须是**稳定的本地盘**。实测放在会复位的 USB 外接盘上时:
#   Milvus 陷入无限重启循环(一晚 750 次) + 后端读模型权重挂死,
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

# ---------- Milvus / 内嵌 etcd ----------
# ⚠️ 下面几个容器/卷/地址都可以被环境变量覆盖，**默认值就是生产值**。
#    覆盖的唯一目的: 让同一套自愈逻辑能在**隔离的复现容器**上被真实验证
#    （交付报告 ops-vrstaff-d1-milvus-heal-2026-11-21.md 的验证就是靠这个）。
MILVUS_CONTAINER="${VRSTAFF_MILVUS_CONTAINER:-vrstaff-milvus}"
MILVUS_IMAGE="docker.m.daocloud.io/milvusdb/milvus:v3.0.2"
# 内嵌 etcd 的数据在 **named volume** 里(不是 bind mount, 原因见 docker-compose.yml
# 里 ETCD_DATA_DIR 上方的注释) ⇒ 宿主机上 $VRSTAFF_DATA_DIR 根本看不到它,
# 任何"看/改 etcd 数据"的动作都必须绕进容器里做。
MILVUS_ETCD_VOLUME="${VRSTAFF_MILVUS_ETCD_VOLUME:-vrstaff-milvus-etcd}"
MILVUS_ETCD_DATA_DIR="${VRSTAFF_MILVUS_ETCD_DATA_DIR:-/var/lib/milvus-etcd}"   # 容器内路径(= compose 的 ETCD_DATA_DIR)
MILVUS_HEALTH_URL="${VRSTAFF_MILVUS_HEALTH_URL:-http://localhost:9091/healthz}"
# 自愈开关: 默认开。一键关 → VRSTAFF_MILVUS_SELF_HEAL=off ./start.sh start
MILVUS_SELF_HEAL="${VRSTAFF_MILVUS_SELF_HEAL:-on}"
# 判定"重启循环"的门槛: 启动窗口内重启次数 >= 该值才算循环
MILVUS_HEAL_RESTART_THRESHOLD="${VRSTAFF_MILVUS_HEAL_RESTART_THRESHOLD:-3}"
# 备份落地的根目录(默认 = 数据根)。备份目录名固定带时间戳，不会覆盖既有数据。
MILVUS_HEAL_BACKUP_ROOT="${VRSTAFF_MILVUS_HEAL_BACKUP_ROOT:-$VRSTAFF_DATA_DIR}"
# 自愈审计日志: 触发原因 / 备份路径 / 清空结果 / 重建后健康检查结果 都在里面
MILVUS_HEAL_LOG="$LOG_DIR/milvus-etcd-heal.log"
# 自愈是否真的动过数据(1 = 动过 ⇒ 集合元数据已重建 ⇒ 必须重新 seed)
MILVUS_SELF_HEALED=0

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
        _jwt_secret=$(python -c "import secrets; print(secrets.token_hex(32))" 2>/dev/null || true)
        if [ -z "$_jwt_secret" ]; then
            _jwt_secret=$(od -An -tx1 -N32 /dev/urandom 2>/dev/null | tr -d ' \n' || true)
        fi
        if [ -n "$_jwt_secret" ]; then
            # 用 python 改写而不是 sed: .env 可能是 CRLF, 且 sed 的转义在
            # Git Bash 与 Linux 上行为不一致 —— 这里要的是"改一行"这件事稳定。
            python - "$ROOT/backend/.env" "$_jwt_secret" <<'PY' 2>/dev/null || true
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
# Milvus 相关: 数据卷属主 + 失败诊断
# ============================================================

# 修复内嵌 etcd 的 named volume 属主。
#
# compose 里 ETCD_DATA_DIR 指向 named volume(milvus-etcd), 它必须待在
# **VM 原生 ext4** 上 —— 放 Windows bind mount 会放大 fsync 延迟,
# etcd 选不出 leader(见 docker-compose.yml 里 ETCD_DATA_DIR 上方的注释)。
#
# 但 named volume 新建时是 root:root 755, 而 Milvus 以 uid=999 运行 ->
# 写不进去。后果不是报错退出, 而是更难查的一条链:
#   InitEtcdServer 失败(can not access data directory: permission denied)
#     -> GetEmbedEtcdClient() 返回 nil
#     -> GetEtcdClient() 解引用 nil
#     -> panic: SIGSEGV (etcd_server.go:23 / etcd_util.go:127)
#     -> 进程带 ExitCode=0 退出 -> restart:unless-stopped 立刻拉起
#     -> 无限重启循环
# 也就是说"换了存储层但忘了 chown"会伪装成和原来一模一样的症状。
# 每次启动都确保属主正确(幂等: 已经是 999:999 就跳过, 不去重写整个目录)。
fix_milvus_etcd_perm() {
    local volume="$MILVUS_ETCD_VOLUME"
    local image="$MILVUS_IMAGE"

    # volume 还不存在 = 还没建过, 此时无所谓属主(下一步 compose 会建)
    if ! docker volume inspect "$volume" >/dev/null 2>&1; then
        return 0
    fi

    local owner
    owner=$(docker run --rm -u root -v "$volume":/etcd --entrypoint sh "$image" \
        -c "stat -c '%u:%g' /etcd 2>/dev/null" 2>/dev/null | tr -d '\r\n ')
    if [ "$owner" = "999:999" ]; then
        return 0
    fi

    info "修正 etcd 数据卷属主 ($owner → 999:999)..."
    if docker run --rm -u root -v "$volume":/etcd --entrypoint sh "$image" \
        -c "chown -R 999:999 /etcd && chmod 700 /etcd" >/dev/null 2>&1; then
        ok "etcd 数据卷属主已修正"
    else
        warn "修正 etcd 数据卷属主失败 —— Milvus 可能陷入无限重启循环"
        return 1
    fi
}

# ============================================================
# Milvus 内嵌 etcd 自愈（脚本层兜底）
# ============================================================
#
# 事故链（2026-11-19 出事，2026-11-21 01:00 本机复现，日志见交付报告）:
#   1) 内嵌 etcd 的 member 目录里**没有 raft 快照**（member/snap/*.snap 缺失）
#      ⇒ 启动时 etcd 只能 "No snapshot found. Recovering WAL from scratch!"
#      ⇒ 每次启动都要把**整个 WAL** 重放一遍。
#   2) WAL 越大重放越慢（实测: WAL 941MB → 重放 3.56s），
#      而 raft 选主超时只有 1s、Milvus 会话初始化的重试预算只有 1.4~1.8s（实测）。
#   3) 重放一慢，会话初始化就先超时 ⇒ 拿到 "etcdserver: leader changed"
#      ⇒ sessionutil.(*Session).Init panic ⇒ 进程死
#      ⇒ restart: unless-stopped 立刻拉起 ⇒ 同一个竞态再输一次
#      ⇒ **无限重启循环**（11-19 实测 RestartCount=13）。
#
# 为什么 WAL 会一直涨: raft 快照由 snapshot-count 触发（etcd 默认 100000 条 applied
# entry），快照不产生 ⇒ WAL 不截断 ⇒ 每次启动都要重放全量 ⇒ 越滚越慢。
# 根因侧的修法是调小 snapshot-count（docker/milvus/embedEtcd.yaml）；
# 本函数是**兜底**——起不来时把 etcd 元数据备份后清空，让 Milvus 重建干净的 etcd。
#
# ⚠️ 代价（必须说清楚）: 清空 member 目录 = **集合元数据一起没了**（向量数据在
#    rdb_data 里没坏，但"有哪些集合"这条信息在 etcd 里）⇒ 必须重新 seed。
#    调用方用 MILVUS_SELF_HEALED 标记这件事。

# 自愈审计日志: 同时打屏 + 落盘。
heal_log() {
    local line
    line="[$(date '+%Y-%m-%d %H:%M:%S')] $1"
    echo "$line"
    printf '%s\n' "$line" >> "$MILVUS_HEAL_LOG" 2>/dev/null || true
}

# 在 milvus 镜像里以 root 身份跑一段 shell（挂载 etcd 数据卷）。
# 为什么绕镜像而不直接操作宿主机: etcd 数据在 Docker named volume 里，
# 宿主机的 bind mount 路径看不到它；而镜像自带 sh/cp/mv/du/ls，不引入新依赖。
# 只挂 named volume（不挂宿主路径）—— 绕开 MSYS 路径转换的坑。
milvus_etcd_exec() {
    docker run --rm -u root -v "$MILVUS_ETCD_VOLUME":/etcd \
        --entrypoint sh "$MILVUS_IMAGE" -c "$1" 2>&1
}

# 判据 A: etcd 的 member 目录里**有没有 raft 快照**。
#   ⚠️ member/snap/db **不是** raft 快照 —— 它是 bbolt 后端文件（业务元数据）。
#      raft 快照是 member/snap/<term>-<index>.snap。
#   没有 raft 快照 ⇒ 启动必须从零重放 WAL ⇒ 重放越慢越容易踩到选主超时。
#   返回 0 = 有快照；1 = 没有（或读不到）。
etcd_has_raft_snapshot() {
    milvus_etcd_exec 'ls /etcd/member/snap/*.snap >/dev/null 2>&1' >/dev/null 2>&1
}

# 判据 B: 日志里有没有 **raft/etcd 启动异常** 的签名。
#   "leader changed"           = Milvus 会话初始化拿到的错误（本事故的直接死因）
#   "no leader at term"        = raft 一直没选出 leader
#   "Recovering WAL from scratch" = etcd 没有 raft 快照, 正在从零重放整个 WAL
#                                  （WAL 太大时 Milvus 就在这段里被拖死 —— 实测
#                                   3.6GB WAL 时容器每次都死在重放阶段, 连 raft
#                                   都没进到选主, 所以这一条也必须算签名）
#
# ⚠️ 必须把"数据目录权限不对"排除掉: 那种失败的签名是
#   "cannot access data directory" + SIGSEGV，它的修法是 chown（fix_milvus_etcd_perm），
#   跟"元数据被 WAL 重放拖垮"是两回事 —— 绝不能在这里把它当成 raft 损坏去清数据。
#
# ⚠️ 谁更"新"谁说了算: 日志里几种签名可能都存在（历史故障 + 当前故障），
#    所以比较它们在日志里**最后一次出现的位置**，只认最新那个。
#
# $1 = 模式: auto(启动路径, 看最近 2000 行) / manual(人工执行, 看最近 6 小时)
# 返回 0 = 最新一次失败是 etcd/raft 侧的问题；1 = 不是。
etcd_raft_broken() {
    local mode="${1:-auto}" log
    if [ "$mode" = "manual" ]; then
        log="$(docker logs --since 6h "$MILVUS_CONTAINER" 2>&1 | tr '\r\n' '  ')"
    else
        log="$(docker logs --tail 2000 "$MILVUS_CONTAINER" 2>&1 | tr '\r\n' '  ')"
    fi

    local perm_off leader_off noleader_off recover_off etcd_off
    perm_off="$(log_last_offset "$log" "cannot access data directory")"
    leader_off="$(log_last_offset "$log" "leader changed")"
    noleader_off="$(log_last_offset "$log" "no leader at term")"
    recover_off="$(log_last_offset "$log" "Recovering WAL from scratch")"
    etcd_off="$leader_off"
    [ "$noleader_off" -gt "$etcd_off" ] 2>/dev/null && etcd_off="$noleader_off"
    [ "$recover_off" -gt "$etcd_off" ] 2>/dev/null && etcd_off="$recover_off"

    # 最新一次失败是"权限不对" ⇒ 不归自愈管（那是 chown 的活）
    if [ "$perm_off" -ge 0 ] 2>/dev/null && [ "$perm_off" -gt "$etcd_off" ] 2>/dev/null; then
        return 1
    fi
    [ "$etcd_off" -ge 0 ] 2>/dev/null && return 0
    return 1
}

# 某个子串在长文本里**最后一次**出现的起始偏移；没出现返回 -1。
# 用法: ${hay%"$needle"*} 去掉"从最后一次出现处到结尾"的后缀，
#       剩下的长度就是最后一次出现的起始位置。
log_last_offset() {
    local hay="$1" needle="$2" prefix
    case "$hay" in
        *"$needle"*) ;;
        *) echo "-1"; return ;;
    esac
    prefix="${hay%"$needle"*}"
    echo "${#prefix}"
}

# 健康检查: 打 /healthz，带超时与重试。
# ⚠️ 判据不能是"容器 running": 2026-11-19 事故里容器一直 running，
#    但 Milvus 每次起来就退（healthcheck 永远不绿）。
# 返回 0 = 真的健康；1 = 超时。
milvus_wait_healthz() {
    local timeout="${1:-120}" i=0 code
    while [ "$i" -lt "$timeout" ]; do
        code="$(http_code "$MILVUS_HEALTH_URL")"
        if [ "$code" = "200" ]; then
            return 0
        fi
        sleep 2
        i=$((i + 2))
    done
    return 1
}

# 备份 + 清空 member 目录。
# 顺序不能反: **先备份 → 校验备份 → 才动原目录**。
# 任何一步失败都停手并保留原目录 —— 宁可让 Milvus 起不来，
# 也不能在没有可用备份的情况下丢元数据。
# 清空用"改名"而不是 rm: 改名是原子的、瞬时的、失败可回退，
# 而且数据仍然留在卷里（member.broken-<ts>），比 rm -rf 多一层保险。
# 返回 0 = 成功；1 = 失败（原目录未被动）。
milvus_etcd_backup_and_reset() {
    local ts backup_dir out rc size
    ts="$(date '+%Y%m%d-%H%M%S')"
    backup_dir="$MILVUS_HEAL_BACKUP_ROOT/milvus-etcd-member-backup-$ts"

    # 上一次自愈已经把 member 改名了（还没起起来）⇒ 无可备份，直接报告。
    if ! milvus_etcd_exec 'test -d /etcd/member' >/dev/null 2>&1; then
        heal_log "member 目录已不存在 —— 上一次自愈已经完成清空，本轮不再重复清理"
        return 0
    fi

    mkdir -p "$backup_dir" || { heal_log "✗ 建备份目录失败: $backup_dir"; return 1; }

    out="$(docker cp "$MILVUS_CONTAINER:$MILVUS_ETCD_DATA_DIR/member" "$backup_dir/member" 2>&1)"; rc=$?
    if [ "$rc" -ne 0 ]; then
        heal_log "✗ 备份失败，停在原地（member 目录未动）: $out"
        return 1
    fi

    # 校验备份：非空才算数。备份是空的 ⇒ 后面绝不能动原目录。
    size="$(du -sk "$backup_dir/member" 2>/dev/null | cut -f1 | tr -d ' \r\n')"
    if [ -z "$size" ] || [ "$size" -lt 1 ] 2>/dev/null; then
        heal_log "✗ 备份校验失败（大小='$size'），停在原地（member 目录未动）"
        return 1
    fi
    heal_log "✓ 备份完成: $backup_dir/member（${size}KB）"

    out="$(milvus_etcd_exec "mv /etcd/member /etcd/member.broken-$ts")"; rc=$?
    if [ "$rc" -ne 0 ]; then
        heal_log "✗ 清空失败，停在原地（原 member 目录仍在）: $out"
        return 1
    fi
    heal_log "✓ 已清空 member 目录（原目录保留在卷内: member.broken-$ts）"
    heal_log "  备份路径: $backup_dir/member"
    return 0
}

# 自愈入口。
# 触发条件 —— **三条同时成立**才动手，缺一条都不碰数据:
#   1) 容器处于重启循环（启动窗口内重启 >= MILVUS_HEAL_RESTART_THRESHOLD）
#   2) etcd member 目录里没有 raft 快照
#   3) 日志里有 raft 选主失败签名（leader changed / no leader at term）
# 排除项: "cannot access data directory"（权限问题）——那是 chown 的活。
#
# $1 = 模式:
#   auto   —— 由启动流程调用; 重启循环的判据由调用方（start_milvus）保证
#   manual —— 运维手动执行; 额外要求"容器当前确实不健康"，
#              否则拒绝（防止在健康实例上误清数据）
# 返回码: 0 = 自愈成功；1 = 自愈失败；2 = 未触发（不该动数据）。
milvus_etcd_self_heal() {
    local mode="${1:-auto}"
    if [ "$MILVUS_SELF_HEAL" = "off" ] || [ "$MILVUS_SELF_HEAL" = "0" ]; then
        heal_log "自愈已关闭（VRSTAFF_MILVUS_SELF_HEAL=$MILVUS_SELF_HEAL）—— 跳过，不动数据"
        return 2
    fi

    if etcd_has_raft_snapshot; then
        heal_log "自愈未触发: etcd 有 raft 快照 —— 启动慢不是 WAL 重放造成的"
        return 2
    fi

    if ! etcd_raft_broken "$mode"; then
        heal_log "自愈未触发: 日志里没有 raft 选主失败签名（leader changed / no leader at term）"
        return 2
    fi

    if [ "$mode" = "manual" ]; then
        local h
        h="$(docker inspect --format='{{.State.Health.Status}}' "$MILVUS_CONTAINER" 2>/dev/null || echo "none")"
        if [ "$h" = "healthy" ]; then
            heal_log "自愈未触发: 容器当前是 healthy —— 没有正在发生的故障，不清数据"
            return 2
        fi
        heal_log "自愈（手动模式）: 容器当前健康状态 = $h"
    fi

    heal_log "自愈触发: [无 raft 快照] + [raft 选主失败] + [${mode} 模式]"
    heal_log "  当前状态: RestartCount=$(docker inspect --format='{{.RestartCount}}' "$MILVUS_CONTAINER" 2>/dev/null || echo '?')"

    # 先切断重启循环再动数据 —— 容器正在写这个目录的时候不能删。
    docker stop "$MILVUS_CONTAINER" >/dev/null 2>&1 || true
    heal_log "  已停止容器（切断重启循环）"

    if ! milvus_etcd_backup_and_reset; then
        heal_log "✗ 自愈失败: 保留原目录，未清空任何数据"
        return 1
    fi

    # 让 Milvus 重建一个干净的 etcd。
    docker start "$MILVUS_CONTAINER" >/dev/null 2>&1 || true
    heal_log "  已重新拉起容器，等待 /healthz ..."

    if ! milvus_wait_healthz 180; then
        heal_log "✗ 自愈后仍未通过 /healthz（180s 超时）—— 备份保留在 $MILVUS_HEAL_BACKUP_ROOT，排查后人工决定是否回填"
        return 1
    fi

    heal_log "✓ 自愈完成: /healthz 回 200，Milvus 恢复健康"
    heal_log "  ⚠️ 集合元数据随 etcd 一起重建了 —— 必须重新 seed 才能恢复检索（向量数据未丢）"
    MILVUS_SELF_HEALED=1
    return 0
}

# Milvus 起不来时的**可执行**诊断。
#
# 为什么不能只说"查看日志: docker logs vrstaff-milvus":
#   Milvus 的日志里 99% 是 etcd 的 raft 噪声 —— "no leader at term N" 每秒几百行,
#   真正的原因(存储层卡死)淹没在里面; 而"容器在反复重启"这个最关键的信号
#   **只存在于 docker inspect 的 RestartCount 里**, 日志里根本看不到。
#
# 已知失败模式(按实测概率排序):
#   1. 存储层卡死(数据目录所在的盘在复位/掉线, USB 外接盘最常见)
#      → Milvus 的 rocksdb 初始化阻塞在 cgo 调用里
#      → **内嵌 etcd 与 Milvus 是同一个进程**, raft 选主同样做不了
#      → Milvus 等 etcd 超时 → 以 ExitCode=0 退出 → restart 拉起 → 再阻塞
#      → 无限重启循环。日志特征: "no leader at term N" + RestartCount 疯涨。
#   2. etcd 数据卷属主不对 → panic: SIGSEGV → 同样 ExitCode=0 → 同样循环。
#   3. 端口被占 → compose up 直接失败(不是循环, 日志里有 bind 报错)。
#
# ⚠️ 本函数**不**自己查磁盘健康: 盘坏时 WMI/CIM 查询本身就会挂住,
#    在启动路径里挂住比报错更糟。这里只给证据 + 给用户一条可粘贴的命令。
diagnose_milvus() {
    local restarts exit_code no_leader data_dir
    restarts=$(docker inspect --format='{{.RestartCount}}' "$MILVUS_CONTAINER" 2>/dev/null || echo "?")
    exit_code=$(docker inspect --format='{{.State.ExitCode}}' "$MILVUS_CONTAINER" 2>/dev/null || echo "?")

    err "──────────── Milvus 诊断 ────────────"
    err "重启次数   : $restarts"
    err "上次退出码 : $exit_code   (0 = 进程自己退的, 不是被 kill)"

    if [ "$restarts" != "?" ] && [ "$restarts" -gt 0 ] 2>/dev/null; then
        err ""
        err "⟂ 容器在反复重启 —— 这不是'启动慢', 是**起来就退**。"
        err "  内嵌 etcd 与 Milvus 同进程: etcd 选不出 leader → Milvus 等超时 →"
        err "  ExitCode=0 退出 → restart 策略立刻拉起 → 再退。无限循环。"
    fi

    no_leader=$(docker logs --tail 300 "$MILVUS_CONTAINER" 2>/dev/null | grep -c "no leader" || true)
    if [ "${no_leader:-0}" -gt 0 ] 2>/dev/null; then
        err ""
        err "⟂ 日志证据: 最近 300 行里有 ${no_leader} 条 'no leader' → etcd 确实没选主"
    fi

    # ⭐ 判别"etcd 元数据已损坏" —— 这不是磁盘问题, 处置完全不同。
    #   反复的非正常重启(ExitCode=0 → restart 拉起)会把内嵌 etcd 的
    #   WAL/快照搞坏: 每次启动都在选主途中 panic, 于是永远起不来。
    #   向量数据(rdb_data)没坏, 坏的只是**元数据**。
    if docker logs --tail 300 "$MILVUS_CONTAINER" 2>/dev/null | grep -q "leader changed"; then
        err ""
        err "⟂ 日志证据: panic: etcdserver: leader changed"
        err "  这是**内嵌 etcd 的 raft 状态损坏**, 与磁盘无关 —— 光换盘治不了。"
        err "  处置: 重置 etcd 元数据(只丢集合元数据, 向量数据仍在 rdb_data),"
        err "        然后重新 seed 重建集合。脚本层已有自愈, 直接跑:"
        err "    ./start.sh milvus-heal    # 备份 member 目录 → 清空 → 重建 → 健康检查"
        err "    ./start.sh seed           # 集合元数据已重建, 必须全量重导语料"
    fi

    # ⭐ 属主不对是另一回事: 修法是 chown, **不是**清数据。
    if docker logs --tail 300 "$MILVUS_CONTAINER" 2>/dev/null | grep -q "cannot access data directory"; then
        err ""
        err "⟂ 日志证据: cannot access data directory (permission denied)"
        err "  这是**数据卷属主不对**, 不是元数据损坏 —— 清数据解决不了, 反而会丢集合。"
        err "  处置: 修正属主后重启（幂等, 已是 999:999 就跳过）:"
        err "    docker run --rm -u root -v $MILVUS_ETCD_VOLUME:/etcd --entrypoint sh \\"
        err "      $MILVUS_IMAGE -c 'chown -R 999:999 /etcd && chmod 700 /etcd'"
    fi

    data_dir="${VRSTAFF_DATA_DIR:-D:/vrstaff-data}"
    err ""
    err "⟂ 优先怀疑存储层: 运行时数据目录 = $data_dir"
    err "  查那个盘刚刚有没有复位/掉线(USB 外接盘的典型故障):"
    err "    powershell -NoProfile -Command \"Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='UASPStor'} -MaxEvents 5 | Select-Object TimeCreated,Id\""
    err "  查 NTFS 有没有报刷盘失败(会损坏数据):"
    err "    powershell -NoProfile -Command \"Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-Ntfs'} -MaxEvents 5 | Select-Object TimeCreated,Id,Message\""
}

# 启动 Milvus 向量数据库（dev 分支替代 ChromaDB+Infinity 方案）
start_milvus() {
    info "启动 Milvus 向量数据库..."
    pull_image_if_needed "docker.m.daocloud.io/milvusdb/milvus:v3.0.2" || exit 1

    # ⚠️ 顺序很要紧: 先确保 named volume 存在且属主正确, 再让容器起来。
    #   反过来的话, 容器会先用 root:root 的卷启动一次, 撞上 panic 再循环。
    docker volume create "$MILVUS_ETCD_VOLUME" >/dev/null 2>&1 || true
    fix_milvus_etcd_perm

    # compose up 只对 compose 管理的容器有意义。
    # 被测/复现容器不在 compose 里 —— 对它 compose up 会去动**生产**容器,
    # 所以按容器名区分: 生产名走 compose, 其他名字只 start。
    if [ "$MILVUS_CONTAINER" = "vrstaff-milvus" ]; then
        if ! compose up -d milvus; then
            err "docker compose up milvus 失败。可能原因:"
            err "  1. Docker Desktop 未运行 → 启动 Docker Desktop 后重试"
            err "  2. 镜像拉取失败 → 检查网络或手动: docker pull docker.m.daocloud.io/milvusdb/milvus:v3.0.2"
            err "  3. 端口 19530/9091 被占用"
            exit 1
        fi
    else
        docker start "$MILVUS_CONTAINER" >/dev/null 2>&1 || true
    fi

    info "等待 Milvus 健康检查（首次启动需初始化 etcd/数据目录，约 30-60 秒）..."
    local i=0
    local restarts_at_start=0
    restarts_at_start=$(docker inspect --format='{{.RestartCount}}' "$MILVUS_CONTAINER" 2>/dev/null || echo 0)
    while [ $i -lt 120 ]; do
        if ! docker inspect "$MILVUS_CONTAINER" >/dev/null 2>&1; then
            err "容器 $MILVUS_CONTAINER 不存在，启动失败"
            err "查看错误: docker compose -f docker/docker-compose.yml up milvus"
            exit 1
        fi
        local status
        status=$(docker inspect --format='{{.State.Health.Status}}' "$MILVUS_CONTAINER" 2>/dev/null || echo "starting")
        if [ "$status" = "healthy" ]; then
            ok "Milvus 就绪 → localhost:19530 (gRPC) / localhost:9091 (管理界面)"
            return 0
        fi

        # ⚠️ 重启风暴检测: 容器反复被拉起 = 起来就退, 再等下去只是白等。
        #   实测一次故障里 Milvus 在几小时内被拉起了 750 次, 每一次都在
        #   同一块坏盘上重试 —— 而那块盘当时正在报 NTFS event 140
        #   ("failed to flush data to the transaction log, corruption may occur")。
        #   所以不但要认出它, 还要**停下来**: 见下面的 protect_storage。
        local now_restarts
        now_restarts=$(docker inspect --format='{{.RestartCount}}' "$MILVUS_CONTAINER" 2>/dev/null || echo 0)
        if [ "$now_restarts" != "?" ] && [ "$now_restarts" -gt "$restarts_at_start" ] 2>/dev/null; then
            if [ $((now_restarts - restarts_at_start)) -ge "$MILVUS_HEAL_RESTART_THRESHOLD" ]; then
                err "Milvus 在反复重启（已重启 $((now_restarts - restarts_at_start)) 次）—— 起来就退，不是启动慢"
                diagnose_milvus
                # ⭐ 先试自愈: 只有"无 raft 快照 + raft 选主失败 + 重启循环"三条同时成立
                #    才会动数据; 条件不满足就保持原来的"停手保护存储层"行为。
                local heal_rc=0
                milvus_etcd_self_heal auto || heal_rc=$?
                if [ "$heal_rc" -eq 0 ]; then
                    ok "Milvus 内嵌 etcd 已自愈，继续等待健康检查..."
                    restarts_at_start=$(docker inspect --format='{{.RestartCount}}' "$MILVUS_CONTAINER" 2>/dev/null || echo 0)
                    i=0
                    continue
                fi
                protect_storage
                exit 1
            fi
        fi

        if [ $((i % 10)) -eq 0 ] && [ $i -gt 0 ]; then
            info "  ...仍在等待 Milvus（当前状态: $status，已等 ${i}s）"
        fi
        sleep 1
        i=$((i + 1))
    done
    err "Milvus 健康检查超时"
    diagnose_milvus
    protect_storage
    exit 1
}

# 检测到"起来就退"时停掉容器, 保护存储层。
#
# 为什么: restart:unless-stopped 在容器**退出**时会拉起, 而 Milvus 起不来
# 时的退出是 ExitCode=0(它自己认为"正常收工"), 于是形成无限重启。
# 每一次重启都在**同一块正在出问题的盘**上重试 —— 实测 750 次重启把
# USB 盘的复位问题从"偶发"变成"持续", NTFS 已经开始报刷盘失败。
#
# docker stop 之后 unless-stopped 不会自动拉起它(手动停的不算异常退出),
# 所以这一条就够, 不用去改 restart 策略。
protect_storage() {
    err ""
    err "⟂ 已停止 vrstaff-milvus 容器, 不再让它反复重启去锤存储层。"
    err "  修好存储层后重新执行 ./start.sh 即可(容器会被重新拉起)。"
    docker stop "$MILVUS_CONTAINER" >/dev/null 2>&1 || true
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
        # ⚠️ 2026-11-06 (8-AH): seed 退出码 1 现在区分两种失败 —— 模块崩了 或
        #   向量路未建成(faqs 回读不等, 8-AG §210 的显式报错出口)。两种都
        #   "warn 但继续启动"(运行时 BM25 降级哲学不变), 但必须说真话。
        warn "数据导入未完全成功 —— 检索可能降级或不可用 (详见上方 [seed] 日志)"
        warn "后端/前端仍会继续启动；修复后强制重导: ./start.sh seed"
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
    start_milvus
    ensure_backend_venv
    download_models_if_needed
    # ⚠️ 自愈动过 etcd ⇒ 集合元数据已被重建 ⇒ 必须全量重导。
    #    否则 seed_if_needed false 会因为"Neo4j 已有节点"跳过整个 seed,
    #    向量集合不存在 ⇒ 检索静默降级（这类"看起来启动了其实半残"最难查）。
    if [ "${MILVUS_SELF_HEALED:-0}" = "1" ]; then
        warn "Milvus 刚做过 etcd 自愈 —— 集合元数据已重建，强制重新导入语料"
        seed_if_needed true
    else
        seed_if_needed false
    fi
    start_backend
    start_frontend

    echo ""
    echo "=============================================="
    ok "全部服务已启动！"
    echo "=============================================="
    echo "  前端对话界面:  http://localhost:$FRONTEND_PORT"
    echo "  后端 API:      http://localhost:$BACKEND_PORT/api/health"
    echo "  Neo4j 浏览器:  http://localhost:27474  (凭据见 docker/.env)"
    echo "  Milvus gRPC:   localhost:19530 (嵌入向量由本地 bge-m3/bge-reranker 计算后写入)"
    echo "  数据持久化:    $VRSTAFF_DATA_DIR\\{neo4j,milvus,models,sqlite,uploads}"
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
    mil_status=$(docker inspect --format='{{.State.Health.Status}}' "$MILVUS_CONTAINER" 2>/dev/null || echo "未启动")
    echo "Milvus  : $mil_status"

    # 内嵌 etcd —— 自愈判据的可观测面。
    # 无 raft 快照 = 每次启动都要从零重放整个 WAL = 慢到会踩到 1s 选主超时。
    if docker volume inspect "$MILVUS_ETCD_VOLUME" >/dev/null 2>&1; then
        if etcd_has_raft_snapshot; then
            echo "  etcd 快照: 有 raft 快照（正常）"
        else
            echo "  etcd 快照: 无 raft 快照 —— 每次启动重放全量 WAL（自愈触发条件之一）"
        fi
    else
        echo "  etcd 快照: 数据卷尚未创建"
    fi
    echo "  自愈开关: $MILVUS_SELF_HEAL（VRSTAFF_MILVUS_SELF_HEAL=off 可一键关）"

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
    start_milvus
    ensure_backend_venv
    seed_if_needed true
}

# 只起 Milvus（不碰后端/前端/Neo4j）—— 排障时用。
cmd_milvus() {
    check_env_tools
    ensure_env_file
    start_milvus
}

# 手动触发 Milvus 内嵌 etcd 自愈。
# 与启动路径里的自动自愈共用同一套判据，**唯一的差别**是：
# 手动模式额外要求"容器当前确实不健康"（健康实例上直接拒绝，不清数据）。
cmd_milvus_heal() {
    check_env_tools
    echo "=============================================="
    echo "  Milvus 内嵌 etcd 自愈（手动）"
    echo "=============================================="
    echo "  容器   : $MILVUS_CONTAINER"
    echo "  数据卷 : $MILVUS_ETCD_VOLUME"
    echo "  备份到 : $MILVUS_HEAL_BACKUP_ROOT/milvus-etcd-member-backup-<时间戳>"
    echo "  开关   : VRSTAFF_MILVUS_SELF_HEAL=$MILVUS_SELF_HEAL"
    echo ""
    echo "  ⚠️ 自愈会清空 etcd 的 member 目录 = 集合元数据一起没了，"
    echo "     必须重新导入语料（./start.sh seed）才能恢复检索。"
    echo ""
    local rc=0
    milvus_etcd_self_heal manual || rc=$?
    case "$rc" in
        0) ok "自愈完成" ;;
        1) err "自愈失败（详见 $MILVUS_HEAL_LOG）"; exit 1 ;;
        2) info "未触发自愈 —— 未满足触发条件，没有动任何数据"; exit 0 ;;
    esac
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
  milvus         只启动 Milvus 容器（不碰 Neo4j/后端/前端）—— 排障用
  milvus-heal    手动触发 Milvus 内嵌 etcd 自愈（条件不满足则拒绝，不动数据）
  help           显示本帮助

首次运行说明:
  1. 需要 Docker Desktop、Python 3.11+、Node.js 18+
  2. 首次会在 backend/.env 生成配置，请填入 DEEPSEEK_API_KEY
  3. 首次安装依赖 + 加载 BGE-M3 模型（约 2GB），耗时较长属正常
  4. 数据持久化在 $VRSTAFF_DATA_DIR\{neo4j,milvus,models,sqlite,uploads}
     （换盘改这一个变量即可：VRSTAFF_DATA_DIR=C:/vrstaff-data，
       compose 的 bind mount 与后端的 6 个路径都由它派生，两边同源）

Milvus 内嵌 etcd 自愈（默认开启）:
  · 只在「无 raft 快照 + raft 选主失败 + 容器重启循环」三条同时成立时才动数据
  · 动作：停容器 → 备份 member 目录 → 清空 → 重建 → /healthz 校验 → 强制重新 seed
  · 一键关闭: VRSTAFF_MILVUS_SELF_HEAL=off ./start.sh start
  · 审计日志: logs/milvus-etcd-heal.log
EOF
}

# ---------- 入口 ----------
case "${1:-start}" in
    start) cmd_start ;;
    stop)  cmd_stop ;;
    status) cmd_status ;;
    logs)  cmd_logs "${2:-backend}" ;;
    seed)  cmd_seed ;;
    milvus) cmd_milvus ;;
    milvus-heal) cmd_milvus_heal ;;
    help|--help|-h) cmd_help ;;
    *) err "未知命令: $1（查看帮助: ./start.sh help）"; exit 1 ;;
esac
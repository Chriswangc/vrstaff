#!/usr/bin/env bash
# ============================================================
# ops/verify_start_sh_default_entry.sh
#   目的: 证明 start.sh 改动**没有破坏原有入口**（默认入口 + 原有子命令 + 参数解析），
#         并给出 "自愈后强制重新 seed" 的**接线层**证据。
#
#   做法: 不碰真实 Docker、不碰真实端口、不碰真实数据目录。
#         用桩(docker/curl)搭两套完全相同的假环境：
#           old = 改动前 (git show <BASE_COMMIT>:start.sh)
#           new = 改动后 (工作区 start.sh)
#         逐个跑默认入口与各子命令，比对 stdout 与外部调用序列。
#
#   用法(在仓库根目录):
#     bash ops/verify_start_sh_default_entry.sh
#   可选环境变量:
#     BASE_COMMIT=9a683f2   基线提交(默认 9a683f2)
#     KEEP_SANDBOX=1        保留沙箱目录不删除
# ============================================================
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE_COMMIT="${BASE_COMMIT:-9a683f2}"
SB="$(mktemp -d "${TMPDIR:-/tmp}/vrstaff-startsh-cmp.XXXXXX")"
SHIM="$SB/shim"
OUT="$SB/out"
mkdir -p "$SHIM" "$OUT"
export STUB_STATE="$OUT/state"
export STUB_LOG="$OUT/calls.log"

cleanup() { [ "${KEEP_SANDBOX:-0}" = "1" ] || rm -rf "$SB"; }
trap cleanup EXIT

echo "############################################################"
echo "# start.sh 入口对照台"
echo "# 仓库    : $REPO_ROOT"
echo "# 基线提交: $BASE_COMMIT"
echo "# 沙箱    : $SB"
echo "# 说明    : 全程使用桩(docker/curl), 不接触真实 Docker / 端口 / 数据目录"
echo "############################################################"

# ---------- 桩: docker ----------
cat > "$SHIM/docker" <<'STUB_DOCKER'
#!/usr/bin/env bash
LOG="${STUB_LOG:-/dev/null}"; STATE="${STUB_STATE:-/tmp/stub-state}"
mkdir -p "$STATE"; printf 'docker %s\n' "$*" >> "$LOG"
cmd="${1:-}"; shift || true
case "$cmd" in
  info) echo "Server Version: 27.0.0-stub"; exit 0 ;;
  images) echo "${1:-}"; exit 0 ;;
  volume) sub="${1:-}"; shift || true
          case "$sub" in inspect) exit 0 ;; create) echo "${1:-}"; exit 0 ;; *) exit 0 ;; esac ;;
  run) c=""; while [ $# -gt 0 ]; do if [ "$1" = "-c" ]; then c="${2:-}"; break; fi; shift; done
       case "$c" in
         *"stat -c"*) echo "999:999"; exit 0 ;;
         *"ls /etcd/member/snap"*) exit 1 ;;   # 无 raft 快照
         *"test -d /etcd/member"*) exit 0 ;;
         *"mv /etcd/member"*) exit 0 ;;
         *chown*) exit 0 ;; *) exit 0 ;;
       esac ;;
  inspect) fmt=""; cont=""
           for a in "$@"; do
             case "$a" in --format=*) fmt="${a#--format=}" ;; --format) ;; *) [ -z "$cont" ] && cont="$a" ;; esac
           done
           case "$fmt" in
             *RestartCount*) if [ "$cont" = "vrstaff-milvus" ]; then
                               f="$STATE/restarts"; n=0; [ -f "$f" ] && n="$(cat "$f")"
                               n=$((n+1)); echo "$n" > "$f"; echo "$n"
                             else echo "0"; fi ;;
             *Health.Status*) if [ "$cont" = "vrstaff-milvus" ]; then
                               if [ -f "$STATE/healed" ]; then echo "healthy"; else echo "${STUB_MILVUS_HEALTH:-healthy}"; fi
                             else echo "healthy"; fi ;;
             *ExitCode*) echo "0" ;; *) exit 0 ;;
           esac ;;
  logs) if [ "${STUB_MILVUS_BROKEN:-0}" = "1" ] && [ ! -f "$STATE/healed" ]; then
          echo "panic: etcdserver: leader changed"; fi; exit 0 ;;
  cp) dst=""; for a in "$@"; do dst="$a"; done
      mkdir -p "$dst" 2>/dev/null && echo stub > "$dst/fake-member-file" 2>/dev/null; exit 0 ;;
  stop|start|restart|rm) if [ "$cmd" = "start" ]; then
            for a in "$@"; do [ "$a" = "vrstaff-milvus" ] && echo healed > "$STATE/healed"; done; fi; exit 0 ;;
  compose) [ "${1:-}" = "version" ] && { echo "Docker Compose version v2.29.0-stub"; exit 0; }; exit 0 ;;
  *) exit 0 ;;
esac
STUB_DOCKER

# ---------- 桩: curl ----------
cat > "$SHIM/curl" <<'STUB_CURL'
#!/usr/bin/env bash
printf 'curl %s\n' "$*" >> "${STUB_LOG:-/dev/null}"
for a in "$@"; do case "$a" in *%{http_code}*) printf '%s' "${STUB_HTTP_CODE:-200}"; exit 0 ;; esac; done
echo '{"status":"healthy"}'
exit 0
STUB_CURL
chmod +x "$SHIM/docker" "$SHIM/curl"
export PATH="$SHIM:$PATH"

# ---------- 假环境骨架 ----------
scaffold() {
    local root="$1"
    mkdir -p "$root/backend/.venv/Scripts" "$root/backend/scripts/dev" \
             "$root/models/bge-m3" "$root/models/bge-reranker-v2-m3" \
             "$root/frontend/node_modules" "$root/docker" "$root/logs" "$root/.run" "$root/data"
    cat > "$root/backend/.venv/Scripts/python.exe" <<'STUB_PY'
#!/usr/bin/env bash
printf 'venv-python %s\n' "$*" >> "${STUB_LOG:-/dev/null}"
case "$*" in
  *check_neo4j_count.py*) echo "${STUB_NEO4J_COUNT:-42}"; exit 0 ;;
  *check_requirements.py*) exit 0 ;;
  *download_models.py*) exit 0 ;;
  *"data.seed_data"*) echo "[stub] seed module executed"; exit 0 ;;
esac
exit 0
STUB_PY
    chmod +x "$root/backend/.venv/Scripts/python.exe"
    printf '{}\n' > "$root/models/bge-m3/config.json"
    printf '{}\n' > "$root/models/bge-reranker-v2-m3/config.json"
    printf 'services: {}\n' > "$root/docker/docker-compose.yml"
    : > "$root/logs/backend.log"; : > "$root/logs/frontend.log"
    cat > "$root/backend/.env" <<ENVEOF
VRSTAFF_DATA_DIR=$root/data
JWT_SECRET_KEY=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
NEO4J_USER=neo4j
NEO4J_PASSWORD=stub-password
NEO4J_URI=bolt://localhost:7687
LLM_PROVIDER=minimax
LLM_API_KEY=stub-llm-key
ENVEOF
    cp "$root/backend/.env" "$root/backend/.env.example"
}

scaffold "$SB/old"; (cd "$REPO_ROOT" && git show "$BASE_COMMIT":start.sh) > "$SB/old/start.sh"
scaffold "$SB/new"; cp "$REPO_ROOT/start.sh" "$SB/new/start.sh"

run_one() {   # $1=变体 $2=标签 $3..=参数
    local v="$1"; shift; local tag="$1"; shift
    export STUB_LOG="$OUT/$v.$tag.calls.log"; rm -f "$STUB_LOG"
    ( cd "$SB/$v" && timeout 180 bash ./start.sh "$@" ) \
        > "$OUT/$v.$tag.stdout.log" 2> "$OUT/$v.$tag.stderr.log"
    echo "exit=$?" >> "$OUT/$v.$tag.stdout.log"
}
run_trace() { # bash -x 追踪版
    local v="$1"; shift; local tag="$1"; shift
    export STUB_LOG="$OUT/$v.$tag.calls.log"; rm -f "$STUB_LOG"
    ( cd "$SB/$v" && timeout 180 bash -x ./start.sh "$@" ) \
        > "$OUT/$v.$tag.stdout.log" 2> "$OUT/$v.$tag.trace.log"
    echo "exit=$?" >> "$OUT/$v.$tag.stdout.log"
}

echo
echo "################ 场景 A: 默认入口(无参数) · 健康环境 ################"
for v in old new; do
    rm -f "$OUT/state/restarts" "$OUT/state/healed"
    export STUB_MILVUS_HEALTH=healthy STUB_MILVUS_BROKEN=0
    run_one "$v" "A.default"
done
echo "--- stdout 差异 (路径差异可忽略) ---"
diff "$OUT/old.A.default.stdout.log" "$OUT/new.A.default.stdout.log" \
  | sed -e 's#/sandbox/old/#<SANDBOX>/#g' -e 's#/sandbox/new/#<SANDBOX>/#g' || true
echo "--- 外部调用序列差异 ---"
diff "$OUT/old.A.default.calls.log" "$OUT/new.A.default.calls.log" \
  | sed -e 's#\\sandbox\\old\\#<SANDBOX>\\#g' -e 's#\\sandbox\\new\\#<SANDBOX>\\#g' || true
echo "(以上若无实质差异 = 默认入口行为与改动前一致)"

echo
echo "################ 场景 B: 默认入口 · Milvus 崩溃循环 ################"
for v in old new; do
    rm -f "$OUT/state/restarts" "$OUT/state/healed"
    export STUB_MILVUS_HEALTH=unhealthy STUB_MILVUS_BROKEN=1
    run_one "$v" "B.broken"
done
echo "--- old 结尾 ---"; tail -n 6 "$OUT/old.B.broken.stdout.log"
echo "--- new 结尾 ---"; tail -n 12 "$OUT/new.B.broken.stdout.log"

echo
echo "################ 场景 D: bash -x 追踪 · 自愈 → 强制重新 seed ################"
for v in old new; do
    rm -f "$OUT/state/restarts" "$OUT/state/healed"
    export STUB_MILVUS_HEALTH=unhealthy STUB_MILVUS_BROKEN=1
    run_trace "$v" "D.break"
    rm -f "$OUT/state/restarts" "$OUT/state/healed"
    export STUB_MILVUS_HEALTH=healthy STUB_MILVUS_BROKEN=0
    run_trace "$v" "D.healthy"
done
echo "--- 崩溃场景: MILVUS_SELF_HEALED / seed_if_needed ---"
grep -nE 'MILVUS_SELF_HEALED|seed_if_needed' "$OUT/old.D.break.trace.log" "$OUT/new.D.break.trace.log" || true
echo "--- 健康场景: MILVUS_SELF_HEALED / seed_if_needed ---"
grep -nE 'MILVUS_SELF_HEALED|seed_if_needed' "$OUT/old.D.healthy.trace.log" "$OUT/new.D.healthy.trace.log" || true

echo
echo "################ 场景 C: 原有子命令逐个对照 ################"
for cmd in help status seed stop bogus; do
    for v in old new; do
        rm -f "$OUT/state/restarts" "$OUT/state/healed"
        export STUB_MILVUS_HEALTH=healthy STUB_MILVUS_BROKEN=0
        run_one "$v" "C.$cmd" "$cmd"
    done
    echo "--- cmd=$cmd ---"
    diff "$OUT/old.C.$cmd.stdout.log" "$OUT/new.C.$cmd.stdout.log" \
      | sed -e 's#/sandbox/old/#<SANDBOX>/#g' -e 's#/sandbox/new/#<SANDBOX>/#g' || true
done

echo
echo "################ 场景 E: milvus-heal 手动模式的正/负判定 ################"
rm -f "$OUT/state/restarts" "$OUT/state/healed"
export STUB_MILVUS_HEALTH=healthy STUB_MILVUS_BROKEN=1
run_one new "E.healthy" milvus-heal
echo "--- 健康容器 + 有 raft 签名(应拒绝) ---"; tail -n 3 "$OUT/new.E.healthy.stdout.log"
rm -f "$OUT/state/restarts" "$OUT/state/healed"
export STUB_MILVUS_HEALTH=unhealthy STUB_MILVUS_BROKEN=1
run_one new "E.unhealthy" milvus-heal
echo "--- 不健康容器 + 有 raft 签名(应自愈) ---"; tail -n 8 "$OUT/new.E.unhealthy.stdout.log"
rm -f "$OUT/state/restarts" "$OUT/state/healed"
export STUB_MILVUS_HEALTH=unhealthy STUB_MILVUS_BROKEN=0
run_one new "E.nosig" milvus-heal
echo "--- 不健康容器 + 无 raft 签名(应不触发) ---"; tail -n 3 "$OUT/new.E.nosig.stdout.log"

echo
echo "对照台结束。证据目录: $OUT"
[ "${KEEP_SANDBOX:-0}" = "1" ] && echo "(KEEP_SANDBOX=1，沙箱保留)" || echo "(沙箱已清理；加 KEEP_SANDBOX=1 可保留)"

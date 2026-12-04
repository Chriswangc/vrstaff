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
#     TMPDIR=...            沙箱落盘位置(默认系统临时目录)
#
#   依赖（全部在仓库内，clone 下来即可跑）:
#     ops/startsh_stubs/docker, ops/startsh_stubs/curl   —— 桩脚本, 与本脚本同仓入库
#     git 历史里的 <BASE_COMMIT>:start.sh                —— 改动前的基线
#   ⚠ 不引用任何仓外路径: 之前版本把桩放在仓外临时目录, 导致别人 clone 下来跑不了
#     这段验收（TEAM.md §3 交付第 1 条「怎么验证」必须可复现）。
# ============================================================
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE_COMMIT="${BASE_COMMIT:-9a683f2}"
STUB_SRC="$REPO_ROOT/ops/startsh_stubs"

# ---------- 前置自检: 桩与基线都必须来自仓库内 ----------
# 为什么要有这道自检: 本脚本必须做到"clone 下来就能跑" —— 桩脚本要随脚本一起入库,
# 基线 start.sh 要能从本仓历史里取到。任何一项缺失都直接退出并说清缺什么,
# 而不是跑到一半报一句看不懂的错。
if ! command -v git >/dev/null 2>&1; then
    echo "✗ 需要 git（用来取基线 start.sh: git show $BASE_COMMIT:start.sh）" >&2
    exit 2
fi
for stub in docker curl; do
    if [ ! -f "$STUB_SRC/$stub" ]; then
        echo "✗ 缺少桩脚本: $STUB_SRC/$stub" >&2
        echo "  桩必须与本脚本同仓入库（ops/startsh_stubs/），否则别人 clone 下来跑不了这段验收。" >&2
        exit 2
    fi
done
if ! git -C "$REPO_ROOT" cat-file -e "$BASE_COMMIT:start.sh" 2>/dev/null; then
    echo "✗ 取不到基线 start.sh: $BASE_COMMIT:start.sh" >&2
    echo "  clone 时请带上完整历史（不要 --depth 1），或用 BASE_COMMIT 指定本仓已有的基线提交。" >&2
    exit 2
fi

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
echo "# 桩来源  : $STUB_SRC/{docker,curl}  ← 仓库内，随脚本入库"
echo "# 沙箱    : $SB"
echo "# 说明    : 全程使用桩(docker/curl), 不接触真实 Docker / 端口 / 数据目录"
echo "#           除仓库自身与本沙箱外，不读取任何仓外路径（可 clone 后独立复跑）"
echo "############################################################"

# ---------- 桩: docker / curl（从仓库内 ops/startsh_stubs/ 安装到沙箱） ----------
cp "$STUB_SRC/docker" "$SHIM/docker"
cp "$STUB_SRC/curl"  "$SHIM/curl"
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

# 把沙箱里的 old/ new/ 目录名归一成 X/（POSIX 与 Windows 两种路径形态都处理）。
# 为什么需要: 沙箱路径本身会出现在 stdout 与外部调用序列里（compose 文件路径、
# 模型目录…），不归一的话 diff 全是路径噪声，读者分不清"路径不同"和"行为不同"。
# 归一只动 old/new 这两个目录名，其它任何内容一律不动 ⇒ 真实差异不会被掩盖。
strip_variant() {   # stdin -> stdout
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line//\/old\//\/X\/}"
        line="${line//\/new\//\/X\/}"
        line="${line//\\old\\/\\X\\}"
        line="${line//\\new\\/\\X\\}"
        printf '%s\n' "$line"
    done
}
# 给一个机器可读的结论（原始 diff 仍完整打印在各场景里，不因判定而丢信息）。
verdict() {   # $1=old文件 $2=new文件 $3=标签
    local n
    n="$(diff <(strip_variant < "$1") <(strip_variant < "$2") 2>/dev/null | grep -c '^[<>]' || true)"
    if [ "${n:-0}" -eq 0 ]; then
        echo "  ✓ $3: 去掉沙箱目录名后**逐字相同**"
    else
        echo "  • $3: 去掉沙箱目录名后仍有 $n 行差异（就是上面 diff 里那些行）"
    fi
}

echo
echo "################ 场景 A: 默认入口(无参数) · 健康环境 ################"
for v in old new; do
    rm -f "$OUT/state/restarts" "$OUT/state/healed"
    export STUB_MILVUS_HEALTH=healthy STUB_MILVUS_BROKEN=0
    run_one "$v" "A.default"
done
echo "--- stdout 差异 (路径差异可忽略) ---"
diff "$OUT/old.A.default.stdout.log" "$OUT/new.A.default.stdout.log" || true
echo "--- 外部调用序列差异 ---"
diff "$OUT/old.A.default.calls.log" "$OUT/new.A.default.calls.log" || true
echo "--- 判定 ---"
verdict "$OUT/old.A.default.stdout.log" "$OUT/new.A.default.stdout.log" "默认入口 stdout"
verdict "$OUT/old.A.default.calls.log" "$OUT/new.A.default.calls.log" "默认入口外部调用序列"
echo "(判定为『逐字相同』= 默认入口行为与改动前一致)"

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
    diff "$OUT/old.C.$cmd.stdout.log" "$OUT/new.C.$cmd.stdout.log" || true
    verdict "$OUT/old.C.$cmd.stdout.log" "$OUT/new.C.$cmd.stdout.log" "cmd=$cmd stdout"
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

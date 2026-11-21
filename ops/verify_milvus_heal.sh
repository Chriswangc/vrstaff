#!/usr/bin/env bash
# 交付报告 ops-vrstaff-d1-milvus-heal-2026-11-21.md 的验收脚本（③ + ④）。
#
# 用法: bash ops/verify_milvus_heal.sh [容器名] [重启次数]
#
# 验的是两件事:
#   ③ 连续重启 N 次，每次都恢复 healthy，且 RestartCount 不再增长（没有无限重启循环）
#   ④ 正常有数据的 Milvus 反复重启 **不会** 被自愈清空（集合元数据仍在）
set -u

CONTAINER="${1:-vrstaff-milvus}"
ROUNDS="${2:-3}"
ETCD_VOLUME="${VRSTAFF_MILVUS_ETCD_VOLUME:-vrstaff-milvus-etcd}"
MILVUS_IMAGE="docker.m.daocloud.io/milvusdb/milvus:v3.0.2"
PY="${VRSTAFF_PYTHON:-backend/.venv/Scripts/python.exe}"

echo "=============================================================================="
echo " 验收：连续重启 $ROUNDS 次，每次恢复 healthy 且数据不被清空"
echo " 容器: $CONTAINER   etcd 卷: $ETCD_VOLUME"
echo " 时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "=============================================================================="

# etcd 的 raft 快照状态（member/snap/*.snap 是 raft 快照；member/snap/db 是 bbolt 后端，
# 两者不是一回事 —— 判"有没有快照"只看 *.snap）
snapshot_state() {
    docker run --rm -u root -v "$ETCD_VOLUME":/etcd --entrypoint sh "$MILVUS_IMAGE" \
        -c 'ls /etcd/member/snap/*.snap 2>/dev/null | wc -l; du -sk /etcd/member/wal 2>/dev/null | cut -f1' \
        2>/dev/null | tr -d '\r' | tr '\n' ' '
}

wait_healthy() {
    local i=0 st=""
    while [ "$i" -lt 90 ]; do
        st="$(docker inspect --format='{{.State.Health.Status}}' "$CONTAINER" 2>/dev/null || echo "gone")"
        [ "$st" = "healthy" ] && { echo "$st"; return 0; }
        sleep 2
        i=$((i + 2))
    done
    echo "$st"
    return 1
}

for round in $(seq 1 "$ROUNDS"); do
    echo ""
    echo "---------------------------- 第 $round 次重启 ----------------------------"
    before_restarts="$(docker inspect --format='{{.RestartCount}}' "$CONTAINER" 2>/dev/null || echo '?')"
    echo "  重启前 RestartCount = $before_restarts"
    docker restart "$CONTAINER" >/dev/null 2>&1
    started="$(date '+%H:%M:%S')"
    health="$(wait_healthy)"
    elapsed=$(( $(date +%s) - $(date -d "$started" +%s) ))
    after_restarts="$(docker inspect --format='{{.RestartCount}}' "$CONTAINER" 2>/dev/null || echo '?')"
    echo "  重启后: health=$health  RestartCount=$after_restarts  耗时≈${elapsed}s"
    snap="$(snapshot_state)"
    echo "  etcd: raft 快照个数=$(echo "$snap" | awk '{print $1}')  WAL=$(echo "$snap" | awk '{print $2}')KB"
    if [ "$health" = "healthy" ] && [ "$after_restarts" = "0" ]; then
        echo "  ⇒ healthy 且 RestartCount 没有增长（没有进入无限重启循环）"
    else
        echo "  ⇒ ✗ 不符合预期"
    fi
    if [ -x "$PY" ] || [ -f "$PY" ]; then
        echo "  集合/数据（自愈不该动它）:"
        "$PY" ops/milvus_state.py "http://localhost:${MILVUS_PORT:-19530}" 2>&1 | sed 's/^/    /' | head -8
    fi
done

echo ""
echo "=============================================================================="
echo " 自愈审计日志（本次验收期间若有自愈触发，这里会有记录）:"
if [ -f logs/milvus-etcd-heal.log ]; then
    tail -n 20 logs/milvus-etcd-heal.log | sed 's/^/  /'
else
    echo "  logs/milvus-etcd-heal.log 不存在 —— 说明本次验收期间自愈**一次都没有触发**"
fi
echo "=============================================================================="

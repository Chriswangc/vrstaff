#!/usr/bin/env bash
# 复现「Milvus 内嵌 etcd 无快照 + 重启循环」的可重复脚本。
#
# ⚠️ 这个脚本**只碰隔离出来的复现容器/卷/数据目录**，绝不碰生产:
#    生产容器 vrstaff-milvus / 生产卷 vrstaff-milvus-etcd / C:/vrstaff-data
#    在本脚本里从头到尾没有被引用过。
#
# 复现原理（2026-11-21 实测）:
#   内嵌 etcd 的 raft 快照由 snapshot-count 触发（etcd 默认 100000 条 applied entry）。
#   复现时用一份 snapshot-count=10 亿 的配置 ⇒ **永远不产生 raft 快照**
#   ⇒ 启动时只能 "No snapshot found. Recovering WAL from scratch!" 重放全量 WAL
#   ⇒ WAL 越大重放越慢 ⇒ 慢到超过 1s 选主超时 ⇒ Milvus 会话初始化拿到
#      "etcdserver: leader changed" ⇒ panic ⇒ 进程死 ⇒ restart 拉起 ⇒ 重启循环。
#
# 用法:
#   bash ops/milvus_etcd_repro.sh up          # 起隔离的复现容器（独立卷/端口/数据目录）
#   bash ops/milvus_etcd_repro.sh load  [N]   # 往 etcd 灌 N 条，把 WAL 撑大
#   bash ops/milvus_etcd_repro.sh cycle       # 重启一次并量 WAL 重放耗时
#   bash ops/milvus_etcd_repro.sh state       # 打印 member 目录 / 快照 / WAL 状态
#   bash ops/milvus_etcd_repro.sh down        # 清理复现产物（不碰生产）
set -u

CONTAINER="vrstaff-milvus-repro"
VOLUME="vrstaff-milvus-etcd-repro"
SCRATCH="${VRSTAFF_REPRO_DIR:-C:/vrstaff-repro}"
REPRO_YAML="$SCRATCH/embedEtcd-repro.yaml"
IMAGE="docker.m.daocloud.io/milvusdb/milvus:v3.0.2"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

write_repro_yaml() {
    mkdir -p "$SCRATCH"
    cat > "$REPRO_YAML" <<'YAML'
# 复现专用配置 —— 只给隔离的复现容器用，**不进生产**。
# 唯一改动: snapshot-count 拉到 10 亿 = 让内嵌 etcd 永远不产生 raft 快照。
listen-client-urls: http://0.0.0.0:2379
advertise-client-urls: http://0.0.0.0:2379
quota-backend-bytes: 4294967296
auto-compaction-mode: revision
auto-compaction-retention: '1000'
snapshot-count: 1000000000
YAML
}

cmd_up() {
    write_repro_yaml
    mkdir -p "$SCRATCH/milvus"
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    docker volume create "$VOLUME" >/dev/null 2>&1 || true
    # named volume 新建时是 root:root 755，而 Milvus 以 uid=999 运行 ⇒ 必须 chown
    docker run --rm -u root -v "$VOLUME":/etcd --entrypoint sh "$IMAGE" \
        -c "chown -R 999:999 /etcd && chmod 700 /etcd" >/dev/null 2>&1
    docker run -d --name "$CONTAINER" --restart unless-stopped --memory 3072m \
        --health-cmd "curl -f http://localhost:9091/healthz" --health-interval 10s \
        --health-timeout 5s --health-retries 10 --health-start-period 60s \
        -p 127.0.0.1:19531:19530 -p 127.0.0.1:9092:9091 -p 127.0.0.1:23791:2379 \
        -e ETCD_USE_EMBED=true -e ETCD_DATA_DIR=/var/lib/milvus-etcd \
        -e ETCD_CONFIG_PATH=/milvus/configs/embedEtcd.yaml -e DEPLOY_MODE=STANDALONE \
        -e COMMON_STORAGETYPE=local -e MILVUS_LOG_LEVEL=info \
        -v "$VOLUME":/var/lib/milvus-etcd \
        -v "$SCRATCH/milvus":/var/lib/milvus \
        -v "$(cygpath -m "$REPRO_YAML" 2>/dev/null || echo "$REPRO_YAML")":/milvus/configs/embedEtcd.yaml:ro \
        -v "$REPO_ROOT/docker/milvus/user.yaml":/milvus/configs/user.yaml:ro \
        "$IMAGE" milvus run standalone
    echo "复现容器已起: $CONTAINER（etcd 客户端口 23791 / 管理口 9092）"
}

cmd_load() {
    local count="${1:-400}"
    python "$REPO_ROOT/ops/milvus_etcd_repro.py" load \
        --endpoint http://127.0.0.1:23791 --count "$count" --value-size 1400000 --workers 6
    cmd_state
}

cmd_cycle() {
    docker restart "$CONTAINER" >/dev/null 2>&1
    sleep "${2:-25}"
    docker logs --since 2m "$CONTAINER" > "$SCRATCH/cycle.log" 2>&1
    python "$REPO_ROOT/ops/milvus_etcd_repro.py" measure "$SCRATCH/cycle.log"
    docker inspect "$CONTAINER" --format 'RestartCount={{.RestartCount}} Status={{.State.Status}} Health={{.State.Health.Status}}'
}

cmd_state() {
    docker run --rm -u root -v "$VOLUME":/etcd --entrypoint sh "$IMAGE" -c '
echo "--- /etcd ---"; ls -la /etcd
echo "--- member/snap (raft 快照 = *.snap；db 是 bbolt 后端，不是快照) ---"
ls -la /etcd/member/snap 2>/dev/null
echo "--- WAL ---"; du -sh /etcd/member/wal 2>/dev/null; ls /etcd/member/wal 2>/dev/null | head'
}

cmd_down() {
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    docker volume rm "$VOLUME" >/dev/null 2>&1 || true
    echo "已清理复现容器与卷（生产卷 vrstaff-milvus-etcd 未动）"
}

case "${1:-up}" in
    up) cmd_up ;;
    load) cmd_load "${2:-400}" ;;
    cycle) cmd_cycle "$@" ;;
    state) cmd_state ;;
    down) cmd_down ;;
    *) echo "用法: $0 {up|load [N]|cycle|state|down}"; exit 1 ;;
esac

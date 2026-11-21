#!/usr/bin/env bash
# 检查复现容器的 etcd 数据卷状态（自愈前后对比用）
set -u
VOL="${1:-vrstaff-milvus-etcd-repro}"
IMG="docker.m.daocloud.io/milvusdb/milvus:v3.0.2"
docker run --rm -u root -v "$VOL":/etcd --entrypoint sh "$IMG" -c '
echo "--- /etcd 根目录 ---"
ls -la /etcd
echo "--- 新的 member（自愈后重建的）---"
ls -la /etcd/member 2>/dev/null
echo "--- member/snap（raft 快照 = *.snap；db 是 bbolt 后端）---"
ls -la /etcd/member/snap 2>/dev/null
echo "--- 被保留的旧 member ---"
ls -d /etcd/member.broken-* 2>/dev/null
du -sh /etcd/member.broken-* 2>/dev/null
'

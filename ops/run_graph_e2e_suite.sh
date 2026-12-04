#!/usr/bin/env bash
# ============================================================
# ops/run_graph_e2e_suite.sh
#   目的: 把「知识图谱相关的浏览器级回归」的环境前置一次性拉起来, 并复跑那 5 个
#         spec 文件 (graph / views / dashboard / displayNames / extensions)。
#
#   为什么需要这个脚本 (四个坑, 都是本轮实测踩出来的):
#
#   ① 容器没起 ⇒ /api/graph 502 ⇒ 那批用例整片红。
#      backend/app/api/graph.py 把任何异常一律转成 HTTPException(502, ...),
#      所以 Neo4j 不可达时前端看到的就是 "图谱接口失败: 502"。
#
#   ② 容器起了但**凭据对不上** ⇒ 照样 502。
#      容器口令在 docker/.env (NEO4J_PASSWORD), 而 backend/.env 里**没有**这一项
#      ⇒ 后端落到 backend/app/config.py 的默认值 "password"
#      ⇒ 认证失败 (Neo4j 日志: The client is unauthorized due to authentication failure)
#      ⇒ /api/graph 依旧 502。
#      ⇒ 本脚本从 docker/.env 读出口令并注入给隔离后端 (只导出, 不打印明文)。
#
#   ③ 隔离后端的数据根是临时目录 ⇒ 后端不挂模型目录 (空闲内存 < 6000MB),
#      检索类用例会 skip。**这不是缺陷, 也不许为了跑绿去改预检阈值** ——
#      本脚本只如实打印空闲内存, 让读报告的人知道 skip 的原因。
#
#   ④ 检索证据态注入通道没开 ⇒ 「HITL 健康态反证」那条用例会**必红**。
#      隔离后端不挂嵌入模型 ⇒ 语义向量路恒故障 ⇒ 真实判定永远是「半残」⇒
#      「检索健康 ⇒ 回答里不出现『语义检索不可用』」这条反证在真实环境里造不出来。
#      后端为此留了一个**注入点**: E2E_RETRIEVAL_EVIDENCE=request 时才会读请求头
#      X-E2E-Retrieval-Evidence (逐字契约见 backend/app/agents/evidence_injection.py
#      与 frontend/e2e/retrievalEvidence.ts)。⇒ 本脚本默认打开这个通道 (见第 5 节)。
#
#   用法 (Git Bash / WSL / Linux 均可):
#     bash ops/run_graph_e2e_suite.sh
#   可选环境变量:
#     E2E_REPO_ROOT=<dir>      前端/后端/编排文件所在的检出目录 (默认: 本脚本的仓库根)
#     E2E_FRONTEND_PORT=13100  vite 端口 (默认 13100, 与 playwright.config.ts 一致)
#     E2E_BACKEND_PORT=18999  隔离后端端口 (默认 18999, 与 globalSetup 一致)
#     SKIP_PLAYWRIGHT=1        只做环境前置与连通性自检, 不跑 Playwright
#     E2E_RETRIEVAL_EVIDENCE   检索证据态注入开关 (默认 request; 外部已设就用外部的值)
#   ⚠️ 本脚本**不停止容器** —— 起完就留着, 方便人手工复验;
#      要停自己动手: docker stop vrstaff-neo4j vrstaff-milvus
#
#   依赖 (全部在仓库内或本机已装, clone 下来即可跑):
#     docker/            —— 仓库自带编排 (本脚本只 start 已有容器, 不新建编排)
#     docker/.env        —— Neo4j 凭据 (gitignored, 不入仓; 见下"缺什么"一节)
#     frontend/          —— 被测代码与 Playwright 配置
#     backend/.venv/     —— 隔离后端解释器 (globalSetup 会用它起 uvicorn)
# ============================================================
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${E2E_REPO_ROOT:-$(cd "$SCRIPT_DIR/.." && pwd)}"
FRONTEND_DIR="$REPO_ROOT/frontend"
BACKEND_DIR="$REPO_ROOT/backend"
COMPOSE_DIR="$REPO_ROOT/docker"

E2E_FRONTEND_PORT="${E2E_FRONTEND_PORT:-13100}"
E2E_BACKEND_PORT="${E2E_BACKEND_PORT:-18999}"
E2E_SPECS="${E2E_SPECS:-e2e/graph.spec.ts e2e/dashboard.spec.ts e2e/displayNames.spec.ts e2e/extensions.spec.ts e2e/views.spec.ts}"
NEO4J_CONTAINER="vrstaff-neo4j"
MILVUS_CONTAINER="vrstaff-milvus"

# 检索类用例的空闲内存门槛 —— 与 frontend/e2e/globalSetup.ts 的
# MODELS_RAM_BUDGET_MB 同值。**只用来如实告知, 不用来改预检**。
MODELS_RAM_BUDGET_MB=6000

fail() { echo "✗ $*" >&2; exit 2; }

echo "############################################################"
echo "# 图谱 e2e 环境拉起 + 复跑"
echo "# 检出目录 : $REPO_ROOT"
echo "# 端口     : vite=$E2E_FRONTEND_PORT  隔离后端=$E2E_BACKEND_PORT"
echo "############################################################"

# ---------- 1) 前置自检 ----------
command -v docker >/dev/null 2>&1 || fail "需要 docker（本脚本只 start 仓库编排里的容器，不新建编排）"
docker info >/dev/null 2>&1 || fail "docker 守护进程连不上（Docker Desktop 没起？）"

[ -d "$FRONTEND_DIR" ] || fail "找不到前端目录: $FRONTEND_DIR"
[ -d "$BACKEND_DIR" ]   || fail "找不到后端目录: $BACKEND_DIR"

# ⚠️ node_modules 若是**符号链接/junction**(多 worktree 场景常用 junction 省磁盘),
#    Vite 的 fs.allow 会把真实路径判成"越界" ⇒ 字体 403 ⇒
#    views.spec.ts 的「切视图不产生失败请求」会拿到**假红**。
#    ⇒ 这里直接拒绝跑, 而不是拿一个已知会被污染的结果当证据。
if [ -L "$FRONTEND_DIR/node_modules" ]; then
  fail "frontend/node_modules 是符号链接/junction ⇒ Vite 拒绝服务字体(403) ⇒ views.spec.ts 会有假红。
  请在 node_modules 是**真实目录**的检出目录里跑：
      E2E_REPO_ROOT=<真实检出目录> bash ops/run_graph_e2e_suite.sh"
fi

if [ ! -f "$COMPOSE_DIR/.env" ]; then
  fail "缺 $COMPOSE_DIR/.env (gitignored, 不入仓)。
  里面需要一行 NEO4J_PASSWORD=<容器口令> —— 它必须与 Neo4j 容器**首次初始化**时用的一致,
  否则后端认证失败, /api/graph 照样 502。
  模板见 $COMPOSE_DIR/.env.example"
fi

# ---------- 2) 空闲内存 (如实打印, 不改预检阈值) ----------
free_mem_mb() {
  local mb=""
  # ⚠️ 顺序有讲究: Git Bash 的 /proc/meminfo **可读但没有 MemAvailable**,
  #    所以必须先确认那一行存在, 否则 awk 会静默返回空串。
  if [ -r /proc/meminfo ] && grep -q '^MemAvailable:' /proc/meminfo 2>/dev/null; then
    mb="$(awk '/^MemAvailable:/ {printf "%d", $2/1024}' /proc/meminfo)"
  elif command -v powershell.exe >/dev/null 2>&1; then
    mb="$(powershell.exe -NoProfile -Command '[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1024)' 2>/dev/null | tr -d '\r')"
  elif command -v free >/dev/null 2>&1; then
    mb="$(free -m | awk '/^Mem:/ {print $7}')"
  fi
  echo "$mb"
}
FREE_MB="$(free_mem_mb)"
[ -n "$FREE_MB" ] || FREE_MB="未知"
echo "空闲内存: ${FREE_MB}MB (检索类用例的门槛是 ${MODELS_RAM_BUDGET_MB}MB)"
if [ "$FREE_MB" != "未知" ] && [ "$FREE_MB" -lt "$MODELS_RAM_BUDGET_MB" ]; then
  echo "  ⇒ 低于门槛 ⇒ 不挂模型目录 ⇒ **检索类用例会 skip** (skip ≠ pass, 报告里必须照实写)"
else
  echo "  ⇒ 高于门槛 ⇒ 允许挂模型目录 ⇒ 检索类用例会跑"
fi

# ---------- 3) 起容器 (复用仓库自带编排) ----------
echo
echo "--- 起容器 ---"
for c in "$NEO4J_CONTAINER" "$MILVUS_CONTAINER"; do
  if docker ps -a --format '{{.Names}}' | grep -qx "$c"; then
    docker start "$c" >/dev/null && echo "started $c"
  else
    echo "容器 $c 不存在 ⇒ 用仓库自带编排创建: (cd $COMPOSE_DIR && docker compose up -d)"
    ( cd "$COMPOSE_DIR" && VRSTAFF_DATA_DIR="${VRSTAFF_DATA_DIR:-C:/vrstaff-data}" docker compose up -d ) || fail "docker compose up -d 失败"
  fi
done

wait_healthy() {  # $1=容器名 $2=超时秒
  local i=0
  while [ "$i" -lt "$2" ]; do
    local st
    st="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$1" 2>/dev/null)"
    if [ "$st" = "healthy" ]; then echo "  $1 = healthy"; return 0; fi
    if [ "$st" = "exited" ] || [ "$st" = "dead" ]; then
      echo "  $1 = $st —— 容器起不来, 贴日志:"; docker logs --tail 30 "$1" 2>&1 | sed 's/^/    /'
      return 1
    fi
    sleep 5; i=$((i+5))
  done
  echo "  $1 在 $2 秒内没到 healthy (当前 $(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null))"
  return 1
}
wait_healthy "$NEO4J_CONTAINER" 180 || fail "Neo4j 没到 healthy ⇒ /api/graph 会 502"
wait_healthy "$MILVUS_CONTAINER" 180 || fail "Milvus 没到 healthy"

# ---------- 4) 注入 Neo4j 凭据 (从 docker/.env 读, 只导出不打印) ----------
# ⚠️ 为什么不写进 backend/.env: 那是**开发实例**的配置, 与隔离后端无关;
#    而隔离后端靠进程环境继承拿到它 (globalSetup 用 ...process.env 起子进程)。
NEO4J_PASSWORD="$(grep -m1 '^NEO4J_PASSWORD=' "$COMPOSE_DIR/.env" | cut -d= -f2- | tr -d '\r')"
[ -n "$NEO4J_PASSWORD" ] || fail "docker/.env 里没有 NEO4J_PASSWORD"
export NEO4J_PASSWORD
echo
echo "--- Neo4j 凭据已从 docker/.env 注入环境 (明文不打印) ---"

# ---------- 5) 打开检索证据态注入通道 (E2E_RETRIEVAL_EVIDENCE) ----------
# 为什么需要它 (2026-11-23 · 浏览器级「HITL 健康态反证」):
#   隔离 e2e 后端**不挂嵌入模型** (见 globalSetup.ts::MODELS_RAM_BUDGET_MB)
#   ⇒ 语义向量路必然故障 ⇒ 检索恒为「半残」(unreliable)
#   ⇒ 「检索健康 ⇒ 回答里不出现『语义检索不可用』」这条反证在真实环境里**造不出来**。
#   后端为此留了一个**测试注入点**: E2E_RETRIEVAL_EVIDENCE=request 时, 后端才去读
#   请求头 X-E2E-Retrieval-Evidence (逐字契约见 backend/app/agents/evidence_injection.py
#   与 frontend/e2e/retrievalEvidence.ts —— 同一份契约的两个落点, 不许各抄一份)。
#
# 关掉会怎样:
#   不设这个变量 ⇒ 后端**完全不看**请求头 ⇒ 那一轮仍是「半残」⇒
#   frontend/e2e/hitl.spec.ts 的「健康态反证」用例**必红**, 报错信息就是
#   「本轮跑批没有打开请求级通道」。那是**红得有名有姓**(它验的就是"注入到底生效没有"),
#   不是误报 ⇒ 不能靠"改用例"绕过, 只能把通道打开。
#
# 影响面 (为什么敢默认打开):
#   · 只作用于**本脚本起的这次 e2e 隔离后端**: globalSetup 用 ...process.env 起
#     uvicorn 子进程 ⇒ 子进程继承得到 ⇒ 生产 profile 不受这条链路影响。
#   · 生产 profile 不设这个变量 ⇒ backend/app/agents/evidence_injection.py 的注入
#     代码一行都不走 ⇒ 检索结果与注入前**逐字等价**。
#   · 开发实况 (backend/.env / 手工起的 uvicorn) 不受影响: 本脚本不碰 backend/.env,
#     也不重启任何开发实例。
#
# 外部已经显式设置过 ⇒ 用外部的值, **不覆盖**别人的设置 (哪怕外部故意设成空串
# = 故意关掉通道, 也照办; 那种情况下健康态反证用例会红, 属预期)。
#
# 取值语义 (逐字契约, backend/app/agents/evidence_injection.py::resolve_evidence_override):
#   request              ⇒ 打开请求级通道: 只在请求带了 X-E2E-Retrieval-Evidence 时改写那一轮
#   healthy/none/...     ⇒ 进程级强制该档位, 请求头被忽略 ⇒ 请求级通道**未**开
#   未设 / 空 / 非法取值 ⇒ 注入关闭, 请求头也不读
if [ "${E2E_RETRIEVAL_EVIDENCE+set}" = "set" ]; then
  EVIDENCE_SOURCE="外部显式设置 (不覆盖)"
else
  E2E_RETRIEVAL_EVIDENCE="request"
  EVIDENCE_SOURCE="脚本默认"
fi
export E2E_RETRIEVAL_EVIDENCE

echo
echo "--- 检索证据态注入通道 ---"
echo "  E2E_RETRIEVAL_EVIDENCE=$E2E_RETRIEVAL_EVIDENCE  ($EVIDENCE_SOURCE)"
case "$E2E_RETRIEVAL_EVIDENCE" in
  request)
    echo "  ⇒ request ⇒ 打开请求级通道 (后端才会读 X-E2E-Retrieval-Evidence)" ;;
  healthy|none|unreliable)
    echo "  ⇒ $E2E_RETRIEVAL_EVIDENCE ⇒ 进程级强制该档位 ⇒ 请求头被忽略、请求级通道**未**打开"
    echo "     ⇒ HITL 健康态反证用例会红 (红得有名有姓: 通道没开)" ;;
  *)
    echo "  ⚠️ 取值不在 {request,healthy,none,unreliable} ⇒ 后端会忽略它并关闭注入"
    echo "     ⇒ HITL 健康态反证用例会红 (红得有名有姓: 通道没开)" ;;
esac

# ---------- 6) 连通性自检: 用后端自己的 settings + 驱动查一次 ----------
echo
echo "--- Neo4j 连通性自检 ---"
PY="$BACKEND_DIR/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="$BACKEND_DIR/.venv/bin/python"
if [ -x "$PY" ]; then
  "$PY" - "$BACKEND_DIR" <<'PYEOF' || fail "Neo4j 连不上（凭据或端口不对）—— /api/graph 会 502"
import sys
sys.path.insert(0, sys.argv[1])
from neo4j import GraphDatabase
from app.config import settings
d = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD),
                         connection_timeout=settings.NEO4J_CONNECTION_TIMEOUT)
with d.session() as s:
    nodes = s.run("MATCH (n) RETURN count(n) AS c").single()["c"]
    edges = s.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
print(f"  {settings.NEO4J_URI} 可达: 节点={nodes} 关系={edges}")
if nodes <= 0:
    print("  ⚠️ 图谱里一个节点都没有 ⇒ graph.spec.ts 会因为「种子图谱为空」而红, 需要先 seed")
d.close()
PYEOF
else
  echo "  (没找到后端 venv 的 python, 跳过自检)"
fi

# ---------- 7) 跑 Playwright ----------
if [ "${SKIP_PLAYWRIGHT:-0}" = "1" ]; then
  echo
  echo "SKIP_PLAYWRIGHT=1 ⇒ 只做环境前置, 不跑 Playwright。"
  echo "要跑就执行(下面这条命令要**自带** E2E_RETRIEVAL_EVIDENCE —— 本脚本 export 的值"
  echo "只活在本脚本的子 shell 里, 你在新终端里手敲不会继承 ⇒ 漏了它 HITL 健康态反证用例会红):"
  echo "  cd $FRONTEND_DIR && E2E_RETRIEVAL_EVIDENCE=$E2E_RETRIEVAL_EVIDENCE npx playwright test $E2E_SPECS"
  exit 0
fi

echo
echo "--- 跑 Playwright ($E2E_SPECS) ---"
cd "$FRONTEND_DIR" || fail "进不去 $FRONTEND_DIR"
export E2E_FRONTEND_PORT E2E_BACKEND_PORT
npx playwright test $E2E_SPECS
RC=$?
echo
echo "Playwright 退出码: $RC"
echo "(后端日志: $FRONTEND_DIR/e2e/.backend.log —— 里面能看到 /api/graph 是 200 还是 502)"
exit $RC

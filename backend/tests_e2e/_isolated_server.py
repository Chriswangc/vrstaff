"""
================================================================
模块名: tests_e2e/_isolated_server.py
作用: **隔离的 uvicorn 子进程**的「算路径 / 造 env / 起进程 / 等就绪」
================================================================
为什么要有这个模块（切片 2 · 接入验收守卫）
------------------------------------------------
  规约 :437-443 的**接入验收守卫四条**要求「用**最小 HR 包**启动」——
  那意味着 E2E 里要同时跑**两个后端进程**：
    · 进程 A：默认包（`packs/it_support`）—— 现有 e2e 全套用它；
    · 进程 B：**临时目录里生成的 HR 包** —— 验收守卫用它。

  ⚠️ 为什么不直接把第二个进程写进 `conftest.py`：
    `conftest.py` 里的隔离 env 是**一份**（给进程 A 用）；进程 B 要的是
    **另一份**（另一个数据根 + 另一个包 + 另一个 BM25 索引路径）。
    ⇒ 若在 conftest 里复制粘贴那份 env，两份迟早漂
      ⇒ 「进程 B 其实写进了生产库」这种事故**没有任何守卫会拦**
      （本目录已经踩过两次同类坑，见 conftest 文件头的说明）。

  ⇒ 本模块把「算路径 / 造 env / 起进程 / 等就绪 / 杀进程树」抽成
    **模块级函数**，`conftest.py` 的进程 A 与验收守卫的进程 B **共用同一份**。

⭐ 隔离契约（三条，逐字来自 `config.Settings._derive_runtime_paths`）
------------------------------------------------------------------
  1. **数据根显式设置 ⇒ 4 条派生路径一律按根重算**（不管它们自己有没有被设过）
     ⇒ env 里必须给 `VRSTAFF_DATA_DIR`（能压过 backend/.env 里的根）。
  2. **BM25 索引按包隔离**：`<root>/packs/<pack_id>/bm25_index.pkl`。
  3. 目录布局必须与派生规则**逐字一致**，否则子进程写的与测试读的不是同一个文件
     （本目录踩过两次：SQLite 版读到生产库、BM25 版读到生产索引 ⇒ 假绿）。

⭐⭐ 切片 5：数据库隔离**从"路径"变成"库名"**
------------------------------------------------------------------
  · 业务表 / 向量表 / checkpointer 现在**同在 PostgreSQL** ⇒ "库文件路径"不存在了，
    隔离必须**换库**：E2E 用 `<生产库名>_e2e`（单测用 `<生产库名>_test`，
    两者也互相分开 ⇒ 单测与 E2E 同时跑不会互相踩唯一键）。
  · 换库这件事**必须由环境变量 `PG_DSN` 完成** —— 业务代码不该知道"测试"这件事。
=================================================================
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 启动超时: uvicorn 冷启动 import langchain 全家桶约 10-30s, 留足余量
SERVER_STARTUP_TIMEOUT = 180.0

#: httpx 读超时: 与 conftest 同款（POST /tasks/{id}/run 是同步执行）
DEFAULT_HTTP_TIMEOUT = 600.0

#: ⭐ 切片 5：E2E 专用库名的后缀。
#:
#: 为什么必须与单元测试的 `_test` 分开:
#:   → 单元测试与 E2E **可能同时跑**（`make test-safe` 分 4 进程跑全量 tests/，
#:     E2E 又是另一条命令）⇒ 共用一个库 ⇒ 两边写同一批表
#:     ⇒ 唯一键冲突 + 用例互相删数据。
#:   ⇒ 单元测试用 `<db>_test`，E2E 用 `<db>_e2e`。
E2E_DB_SUFFIX = "_e2e"

#: 生产库 DSN 的兜底（与 backend/.env 的 PG_DSN 同口径）
DEFAULT_PG_DSN = "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff"


def e2e_pg_dsn(base_dsn: str | None = None, *, suffix: str = E2E_DB_SUFFIX) -> str:
    """生产库 DSN → **E2E 专用库** DSN（只换库名，其余原样）。

    ⚠️ 为什么不能直接用生产库:
       → E2E 起的是**完整 app**（含种子 admin、会话、任务、审批、trace），
         它会**真的写库** ⇒ 子进程直连生产库 = E2E 把测试数据写进生产数据。
         （SQLite 时代靠"临时文件路径"天然隔离，迁到 PG 后这条前提没了。）
       → 隔离必须**换库**，且库名由生产库名派生 ⇒ 不会撞上生产库。

    ⭐ `suffix` 是给**第二个后端进程**用的（切片 5 踩到）:
       E2E 里会起**两个**后端（默认包 A + 临时 HR 包 B）⇒ 如果它俩共用同一个
       E2E 库，两边的 **admin 种子密码不同** ⇒ 后 seed 的那个把密码改掉 ⇒
       先 seed 的那个进程登录 401（症状与"用户没建"一模一样）。
       ⇒ 每个进程必须**各占一个库**。
    """
    raw = (base_dsn or os.environ.get("PG_DSN") or DEFAULT_PG_DSN).strip()
    parts = urlsplit(raw)
    db_name = parts.path.lstrip("/") or "vrstaff"
    if db_name.endswith(suffix):
        e2e_db = db_name
    else:
        e2e_db = db_name + suffix
    return urlunsplit((parts.scheme, parts.netloc, "/" + e2e_db, parts.query, parts.fragment))


def ensure_e2e_database(e2e_dsn: str, *, reset: bool = False) -> bool:
    """保证 E2E 库存在且 schema 最新（幂等）。返回**是否就绪**。

    ⚠️ 失败**不抛**: E2E 起的是完整 app，PG 不可达时子进程会自己降级
      （/api/health 报 degraded），整套 E2E 仍应能跑完并如实报降级。

    ⭐⭐ `reset=True` = **先删再建**（切片 5 实测踩到）:
      应用启动时的 admin 种子是「**已存在就跳过**」（这是**生产**该有的行为 ——
      每次重启都重置管理员密码是安全倒退，不能为了测试改它）。
      ⇒ E2E 库若是上一轮留下的，那个 admin 的**密码是上一轮的随机值** ⇒
        本轮登录 401 ⇒ 症状是"服务不可用"，真因是**库是脏的**。
      ⇒ E2E 每轮开始时用 reset=True 重建（FORCE 会踢掉残留连接）。

    ⚠️ 为什么不默认 reset=True: `build_server_env` 会被**单元守卫**
      （tests/test_e2e_path_isolation_guard.py）调用 ⇒ 那时把 E2E 库删了
      会打断**正在跑的 E2E** ⇒ 删库必须由**跑 E2E 的那一层**显式要求。
    """
    try:
        import psycopg

        parts = urlsplit(e2e_dsn)
        db_name = parts.path.lstrip("/")
        admin_dsn = urlunsplit(
            (parts.scheme, parts.netloc, "/postgres", parts.query, parts.fragment)
        )
        safe = "".join(ch for ch in db_name if ch.isalnum() or ch == "_")
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
                exists = cur.fetchone() is not None
                if exists and reset:
                    cur.execute(f'DROP DATABASE IF EXISTS "{safe}" WITH (FORCE)')
                    exists = False
                if not exists:
                    cur.execute(f'CREATE DATABASE "{safe}"')
    except Exception as exc:  # noqa: BLE001 —— 建库失败不该让整套 E2E 死掉
        print(f"[e2e] ⚠️ E2E 库 {e2e_dsn.split('@')[-1]} 不可用（{type(exc).__name__}）")
        return False

    try:
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
        # ⚠️ alembic/env.py 从 settings.PG_DSN 取连接串 ⇒ 先把 settings 指到 E2E 库
        #   （app.config 早已 import 过 ⇒ 改属性才生效，改环境变量来不及）。
        from app.config import settings

        settings.PG_DSN = e2e_dsn
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001
        print(f"[e2e] ⚠️ E2E 库 schema 迁移失败（{type(exc).__name__}: {exc}）")
        return False
    return True


def link_real_models(target: Path) -> str | None:
    """把**真实模型目录**链接到 `target`（O(1), 不复制 4.5GB）。

    为什么要链接而不是复制: 模型是 ~4.4GB 的**只读资产**, 复制一份要几分钟,
    而链接是 O(1) 的（与浏览器级 E2E `frontend/e2e/globalSetup.ts::linkModels`
    同一套路）。

    ⚠️ 不 import app.config: E2E 的规矩是「测试进程与被测进程零共享状态」,
      而且 config 的路径字段在**测试进程**里指向的常常是**生产** ——
      拿它来算模型目录, 就是在拿生产路径当真相。
      ⇒ 这里只认**环境变量**(conftest 顶部已 load_dotenv 过 backend/.env):
        E2E_MODELS_DIR > MODELS_DIR > <VRSTAFF_DATA_DIR>/models。
      都没有 ⇒ 返回 None(向量路降级), **绝不猜 config 的默认值** ——
      默认值指向 D: 的迁移前旧副本(那块盘每 16 秒复位一次), 读它会挂死。

    ⚠️ `target` 必须是**尚不存在**的路径: 存在 ⇒ 直接跳过（不覆盖已有目录）。

    返回: "symlink -> <real>" / "junction -> <real>" / None
    """
    explicit = os.environ.get("E2E_MODELS_DIR") or os.environ.get("MODELS_DIR")
    if explicit:
        real = Path(explicit)
    else:
        root = os.environ.get("VRSTAFF_DATA_DIR")
        if not root:
            return None
        real = Path(root) / "models"
    if not real.is_dir():
        return None

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return None
    try:
        os.symlink(real, target, target_is_directory=True)
        return f"symlink -> {real}"
    except OSError:
        pass
    if os.name == "nt":
        # Windows: os.symlink 需要「开发者模式」或管理员; junction 不需要。
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(target), str(real)],
            capture_output=True,
            text=True,
            errors="replace",
        )
        if proc.returncode == 0:
            return f"junction -> {real}"
    return None


def free_port() -> int:
    """向 OS 要一个空闲端口（绑定后立即释放；极小概率被抢, 可接受）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def stop_process_tree(proc: subprocess.Popen) -> None:
    """杀掉服务进程整棵树（Windows 用 taskkill /T）。"""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def make_isolated_paths(root: Path, pack_id: str) -> dict[str, Path]:
    """按**派生规则**算出这个隔离根下的全部权威路径。

    ⚠️ 布局必须与 `config.Settings._derive_runtime_paths` **逐字一致**
    （根显式时 4 条派生路径全部按根重算 ⇒ 注入值会被覆盖）。
    ⛔ 切片 5.5：SQLite 已退役 ⇒ 这里**不再有** `sqlite_path` /
       `checkpoint_db_path`；数据库隔离改由 **PG_DSN**（`<生产库名>_e2e`）承担。
    """
    root = Path(root)
    upload_dir = root / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    workspace_dir = root / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    # ⚠️ models_dir **故意不建目录**: 它是「真实模型目录」的链接目标
    #   （Windows: junction; 见 `link_real_models`）⇒ 提前建出来会让
    #   `target.exists()` 变真 ⇒ 链接被跳过 ⇒ 嵌入模型目录消失
    #   ⇒ 摄取路径必然失败（实测 6 条 fullstack 用例红）。
    models_dir = root / "models"
    pack_dir = root / "packs" / pack_id
    pack_dir.mkdir(parents=True, exist_ok=True)
    return {
        "root": root,
        "upload_dir": upload_dir,
        "workspace_dir": workspace_dir,
        "models_dir": models_dir,
        "pack_dir": pack_dir,
        "bm25_index_path": pack_dir / "bm25_index.pkl",
    }


def build_server_env(
    paths: dict[str, Path],
    port: int,
    *,
    jwt_secret: str,
    admin_password: str,
    extra_env: dict[str, str] | None = None,
    db_suffix: str = E2E_DB_SUFFIX,
    reset_db: bool = False,
) -> dict[str, str]:
    """造子进程的 env（**隔离四件套 + 降级开关**，逐条对齐 conftest 的既有口径）。

    :param extra_env: 额外注入（如 `VRSTAFF_DOMAIN_PACK` 指向临时包目录）
    :param db_suffix: 这个进程占用的**库名后缀**（不同进程必须不同 ⇒ 见
        `e2e_pg_dsn` 的说明：两个进程共用一个库 ⇒ admin 种子密码互相覆盖 ⇒ 401）
    :param reset_db: 是否**先删再建**这个库（每轮 E2E 开始时应当 True ⇒
        否则会继承上一轮那个 admin 的旧密码 ⇒ 登录 401）
    """
    # ⭐ 切片 5：先备好 E2E 专用库（建库 + Alembic 迁移），再把 PG_DSN 指过去。
    #   顺序不能反：子进程起来时 schema 必须已就位，否则第一句查询就炸。
    e2e_dsn = e2e_pg_dsn(suffix=db_suffix)
    ensure_e2e_database(e2e_dsn, reset=reset_db)

    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
        # ⭐⭐⭐ 数据根 = 本次运行的隔离目录（能压过 backend/.env 里的根）
        "VRSTAFF_DATA_DIR": str(paths["root"]),
        # ⭐ 切片 5：业务库 + 向量表 + checkpointer **同在 PG** ⇒ 子进程必须
        #   指向 **E2E 专用库**（`<生产库名>_e2e`），否则 E2E 把种子 admin /
        #   会话 / 任务 / trace 直接写进**生产库**。
        "PG_DSN": e2e_dsn,
        "UPLOAD_DIR": str(paths["upload_dir"]),
        "BM25_INDEX_PATH": str(paths["bm25_index_path"]),
        "WORKSPACE_DIR": str(paths["workspace_dir"]),
        "MODELS_DIR": str(paths["models_dir"]),
        # ⭐ 包自带写工具（IT 工单，EXTERNAL 档）的状态文件落点 —— 落在**隔离根**里
        #   ⇒ 「工单真的建出来了」有独立于接口的效果层证据可读
        #   （浏览器级审批回归靠它断言「批前没有工单、批后有工单」）。
        #   ⚠️ 绝不写进包目录：那是版本控制的资产，运行产物不许污染它。
        "VRSTAFF_TICKET_STATE_FILE": str(paths["root"] / "it_ticketing.json"),
        # 降级开关：显式关闭，行为确定
        "WEKNORA_ENABLED": "false",
        "TASK_SCHEDULER_ENABLED": "false",
        "VRSTAFF_DISABLE_MODEL_WARMUP": "1",
        "RERANK_ENABLED": "false",
        "MODEL_LOAD_ON_REQUEST": "true",
        # 启动期导入包内文档（规约决策 47）—— **只跑词法路**
        # （BM25 只要包文件，不需要 Milvus / 嵌入模型 ⇒ 有真语料可检索）
        # ⭐ 切片 3：加上 `tools` 阶段 —— **领域工具的发现**（决策 28）。
        #   不开的话，包自带的工具在 e2e 里**永远不存在** ⇒
        #   「EXTERNAL 动作停在风险闸上」这条性质**没有对象** ⇒
        #   审批闭环那条用例只能测「没有审批单时的空态」⇒ **假绿**。
        #   ⚠️ `tools` 阶段只拉起 MCP server 子进程列工具，不需要模型/向量库。
        "VRSTAFF_PACK_IMPORT_STAGES": "bm25,tools",
        # 可复现凭据（会话期生成）
        "JWT_SECRET_KEY": jwt_secret,
        "ADMIN_SEED_PASSWORD": admin_password,
        "PORT": str(port),
    }
    if extra_env:
        env.update(extra_env)
    return env


def spawn_server(env: dict[str, str], log_path: Path, port: int) -> subprocess.Popen:
    """起一个 uvicorn 子进程（日志落 `log_path`）。

    ⭐⭐ Windows 上必须显式给 **Selector loop factory**（切片 5 实测踩到）:
      uvicorn 0.53 在 Windows 默认选 **Proactor**（uvicorn/loops/asyncio.py），
      而 psycopg3 的**异步**驱动不支持 Proactor ⇒ checkpointer 的异步 PG 池
      建不起来（实测: `pool initialization incomplete after 30.0 sec`）
      ⇒ 凡是走 `/api/chat` 的 E2E 用例全部收到 `error` 事件。
      ⚠️ 症状极具误导性（"LLM 报错 / 服务不可用" ⇒ 人会去看 LLM 与网络），
      真因却在**事件循环策略**上 ⇒ 修法只有一个字：`--loop`。
      非 Windows 平台不用给（默认就是 Selector/uvloop）。
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    if sys.platform == "win32":
        cmd += ["--loop", "app.storage.loop:selector_loop_factory"]
    with open(log_path, "ab") as log_file:
        return subprocess.Popen(
            cmd,
            cwd=str(BACKEND_ROOT),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )


def read_log_tail(log_path: Path, lines: int = 60) -> str:
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace")
        return "\n".join(content.splitlines()[-lines:])
    except OSError:
        return "(日志文件不可读)"


def wait_until_ready(
    proc: subprocess.Popen,
    base_url: str,
    log_path: Path,
    *,
    timeout: float = SERVER_STARTUP_TIMEOUT,
) -> None:
    """等进程就绪（**收到 HTTP 响应**即算就绪）。

    ⚠️ 不能用「==200」判就绪：`/api/health` 在依赖降级时回 **503**
    （本机没起 Docker ⇒ 必然降级）⇒ 用 200 判会永远等不到 → 假死。
    依赖是否可用由各用例自己断言。
    """
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = read_log_tail(log_path)
            raise RuntimeError(
                f"E2E 服务进程启动即退出 (exit={proc.returncode})。\n"
                f"--- uvicorn 日志尾部 ---\n{tail}"
            )
        try:
            resp = httpx.get(f"{base_url}/api/health", timeout=10.0)
            if resp.status_code in (200, 503):
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    stop_process_tree(proc)
    tail = read_log_tail(log_path)
    raise RuntimeError(
        f"E2E 服务 {timeout}s 内未就绪。\n--- uvicorn 日志尾部 ---\n{tail}"
    )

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
  1. **数据根显式设置 ⇒ 6 条派生路径一律按根重算**（不管它们自己有没有被设过）
     ⇒ env 里必须给 `VRSTAFF_DATA_DIR`（能压过 backend/.env 里的根）。
  2. **BM25 索引按包隔离**：`<root>/packs/<pack_id>/bm25_index.pkl`。
  3. 目录布局必须与派生规则**逐字一致**，否则子进程写的与测试读的不是同一个文件
     （本目录踩过两次：SQLite 版读到生产库、BM25 版读到生产索引 ⇒ 假绿）。
================================================================
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 启动超时: uvicorn 冷启动 import langchain 全家桶约 10-30s, 留足余量
SERVER_STARTUP_TIMEOUT = 180.0

#: httpx 读超时: 与 conftest 同款（POST /tasks/{id}/run 是同步执行）
DEFAULT_HTTP_TIMEOUT = 600.0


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
    （根显式时 6 条派生路径全部按根重算 ⇒ 注入值会被覆盖）。
    """
    root = Path(root)
    sqlite_dir = root / "sqlite"
    sqlite_dir.mkdir(parents=True, exist_ok=True)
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
        "sqlite_dir": sqlite_dir,
        "sqlite_path": sqlite_dir / "conversations.db",
        "checkpoint_db_path": sqlite_dir / "checkpoints.db",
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
) -> dict[str, str]:
    """造子进程的 env（**隔离四件套 + 降级开关**，逐条对齐 conftest 的既有口径）。

    :param extra_env: 额外注入（如 `VRSTAFF_DOMAIN_PACK` 指向临时包目录）
    """
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
        # ⭐⭐⭐ 数据根 = 本次运行的隔离目录（能压过 backend/.env 里的根）
        "VRSTAFF_DATA_DIR": str(paths["root"]),
        "SQLITE_PATH": str(paths["sqlite_path"]),
        "UPLOAD_DIR": str(paths["upload_dir"]),
        "CHECKPOINT_DB_PATH": str(paths["checkpoint_db_path"]),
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
    """起一个 uvicorn 子进程（日志落 `log_path`）。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log_file:
        return subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn",
                "app.main:app",
                "--host", "127.0.0.1",
                "--port", str(port),
            ],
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

"""
================================================================
守卫: 运行时数据根必须是**单一真相源**, 且换根不能搬一半
================================================================

背景(2026-10-20):
    运行时数据原本散落在两处硬编码 ——
      - docker-compose.yml 的 bind mount: D:/vrstaff-data/...
      - backend/app/config.py 的 6 个路径字段: D:/vrstaff-data/...
    两份真相源意味着"换存储盘"这件事**只改了一半**就会分裂脑:
      容器写新盘, 后端读旧盘 → 数据看似导入了, 检索却恒空, 且没有任何报错。

现在由 VRSTAFF_DATA_DIR 统一派生:
    - compose: ${VRSTAFF_DATA_DIR:-D:/vrstaff-data}/...
    - backend: app/config.py::Settings._derive_runtime_paths

本守卫守三条性质:
    1. 根**没**被显式设置时, 行为与改造前一字不变
       (backend/.env 里显式钉住的路径照旧生效, 其余按默认根派生);
    2. 根**被**显式设置时, 4 个路径**整棵**跟着走
       —— 哪怕 .env 里钉死了其中几条(实测钉了 4 条)。
       "只搬一半"比"不搬"更危险: 它是静默的分裂脑;
    3. 根用默认值时, 单个字段仍可单独覆盖(不被派生覆盖)。

外加两条结构守卫:
    4. compose 里不得再出现"裸的" D:/vrstaff-data 挂载源(必须走变量);
    5. start.sh 必须 export VRSTAFF_DATA_DIR
       —— 否则 compose 用默认值、后端用别的值, 又是分裂脑。

⭐ 切片 5.5：派生字段从 6 条变成 **4 条** —— SQLITE_PATH /
   CHECKPOINT_DB_PATH 随 SQLite 整体退役被**物理删除**（见 app/config.py）。
   ⇒ 这里多了一条守卫：那两个字段**不许复活**（复活 = 静默分叉的入口）。
================================================================
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

#: 由数据根派生的 4 个路径字段
DERIVED_FIELDS = (
    "MODELS_DIR",
    "BM25_INDEX_PATH",
    "UPLOAD_DIR",
    "WORKSPACE_DIR",
)

#: ⭐ 切片 5.5：随 SQLite 退役被**物理删除**的路径字段。
#:
#: 为什么必须钉住"不许复活":
#:   → 留着 = 部署时仍可能有人把 PG_DSN 配错、而这两个字段"看起来还在用"
#:     ⇒ 静默分叉（库在 PG，数据在 SQLite 文件）;
#:   → 更硬的一条: D: 是 USB 外接盘，读它会挂住 ⇒ 任何回落到这两个字段
#:     的代码路径都会**挂死**而不是报错。
RETIRED_PATH_FIELDS = (
    "SQLITE_PATH",
    "CHECKPOINT_DB_PATH",
)

#: 默认激活包的 id（`VRSTAFF_DOMAIN_PACK=packs/equipment_ops` 的目录名）。
#:
#: ⚠️ 为什么这里**写死**而不读 `settings.PACK_ID`：
#:   守卫要断言"产品算出来的值" ⇒ 期望值必须由守卫**自己**算出来；
#:   从产品代码里取期望值 = 让被测对象给自己判卷。
DEFAULT_PACK_ID = "equipment_ops"


def _expected_from_root(root: str) -> dict[str, str]:
    root = root.rstrip("/\\")
    return {
        "MODELS_DIR": f"{root}/models",
        # ⭐ BM25 索引是**包拥有的**（它索引的是包内文档的切块）：
        #   换包后旧索引必须留在旧位置，而不是被新包覆盖
        #   —— 否则"上一个包的词条还在新包的索引里"，切包不串味就破了。
        #   其余 3 条仍是机器级（模型权重 / 上传原件 / 沙箱工作区与垂类无关）。
        "BM25_INDEX_PATH": f"{root}/packs/{DEFAULT_PACK_ID}/bm25_index.pkl",
        "UPLOAD_DIR": f"{root}/uploads",
        "WORKSPACE_DIR": f"{root}/workspace",
    }


def _env_values() -> dict[str, str]:
    """读 backend/.env(只取键值对, 不打印任何密钥)。"""
    from dotenv import dotenv_values

    env_path = BACKEND_ROOT / ".env"
    if not env_path.exists():
        return {}
    return {k: v for k, v in dotenv_values(env_path).items() if v is not None}


def _explicit_value(field: str) -> str | None:
    """这个字段当前**显式**的值, 按 pydantic-settings 的真实优先级取。

    优先级: os.environ > backend/.env > (未设置)
    ⚠️ 必须把 os.environ 算进去: 测试的 conftest 会用 monkeypatch.setenv
       把 UPLOAD_DIR 指向临时目录做隔离(防测试写生产目录),
       而环境变量优先级高于 .env —— 只看 .env 会误判成"被派生了"。
    """
    if field in os.environ:
        return os.environ[field]
    return _env_values().get(field)


# ========== 切片 5.5: 退役字段不许复活 ==========


def test_retired_sqlite_path_fields_are_gone():
    """⛔ SQLITE_PATH / CHECKPOINT_DB_PATH 必须**不存在**于 Settings。

    为什么这条比"派生对不对"更要紧:
      → 这两个字段只要还在, 就会有人（旧的部署脚本/旧的运维手册/新的同事）
        以为"改一下它就能换库" ⇒ 库在 PG、数据在 SQLite 文件 ⇒ 静默分叉;
      → 而且它们的默认值指向 D:（会复位的外接盘）⇒ 读它会**挂死**而不是报错。
    """
    from app.config import Settings

    fields = set(Settings.model_fields)
    revived = [f for f in RETIRED_PATH_FIELDS if f in fields]
    assert not revived, (
        f"Settings 里又出现了已退役的路径字段: {revived} —— "
        "SQLite 已整体退役, 业务表/向量表/checkpointer 同在 PostgreSQL(PG_DSN); "
        "复活这两个字段 = 静默分叉的入口。"
    )


# ========== 性质 1: 根没被显式设置 → 行为与改造前一致 ==========


def test_default_root_keeps_explicit_env_paths(monkeypatch):
    """根没显式设置时: 显式设置过的字段保持其显式值, 其余按默认根派生。

    这条是"改造不许改变现状"的保证 —— 线上 .env 长什么样都不该受影响。

    ⚠️ 必须把环境**摘干净**再断言:
      app/config.py 在 import 时 load_dotenv() → .env 的值进了 os.environ
      → 之后每个 Settings() 都认为"根被显式设置"(本机 .env 里就是
      VRSTAFF_DATA_DIR=C:/vrstaff-data)。于是"根没被显式设置"这个前提
      在真机上**不成立**, 测试会去断言一条当前不成立的不变量 ——
      表现是永远红的假失败, 而且报错指向"派生逻辑坏了", 排查方向完全错。
      这里要验的是**规则本身**, 所以: _env_file=None + 清掉相关环境变量。
    """
    from app.config import Settings

    for var in ("VRSTAFF_DATA_DIR", *DERIVED_FIELDS):
        monkeypatch.delenv(var, raising=False)

    explicit = {
        "MODELS_DIR": "D:/keep-me/models",
        "UPLOAD_DIR": "D:/keep-me/uploads",
    }
    settings = Settings(_env_file=None, **explicit)
    root = settings.VRSTAFF_DATA_DIR
    expected = _expected_from_root(root)

    for field in DERIVED_FIELDS:
        actual = getattr(settings, field)
        if field in explicit:
            assert actual == explicit[field], (
                f"{field} 被显式设置成 {explicit[field]!r}, 但实际拿到 {actual!r} —— "
                "根没被显式设置时不该改动它"
            )
        else:
            assert actual == expected[field], (
                f"{field} 未被显式设置, 应按默认根派生为 {expected[field]!r}, "
                f"实际是 {actual!r}"
            )


# ========== 性质 2: 根被显式设置 → 整棵树一起搬 ==========


def test_explicit_root_moves_every_derived_path():
    """构造参数指定根 → 4 个路径全部跟着走, 不留"半迁移"。"""
    from app.config import Settings

    settings = Settings(VRSTAFF_DATA_DIR="C:/vrstaff-data")
    expected = _expected_from_root("C:/vrstaff-data")

    for field in DERIVED_FIELDS:
        assert getattr(settings, field) == expected[field], (
            f"{field} 没跟着根走 —— 只搬一半就是分裂脑"
            f"(容器写新盘 / 后端读旧盘 → 数据看似导入了, 检索却恒空)"
        )


def test_env_var_root_moves_every_derived_path(monkeypatch):
    """环境变量指定根 → 4 个路径全部跟着走。

    这是 start.sh export VRSTAFF_DATA_DIR 走的那条路径, 必须一致。
    """
    from app.config import Settings

    monkeypatch.setenv("VRSTAFF_DATA_DIR", "E:/data-root")
    settings = Settings()
    expected = _expected_from_root("E:/data-root")

    for field in DERIVED_FIELDS:
        assert getattr(settings, field) == expected[field], (
            f"{field} 没跟着环境变量里的根走"
        )


# ========== 性质 3: 根用默认值 → 单个字段仍可单独覆盖 ==========


def test_single_field_override_still_wins_when_root_is_default(monkeypatch):
    """根是默认值时, 单个字段的显式覆盖不被派生覆盖。"""
    from app.config import Settings

    # ⚠️ 同上: 必须摘干净环境(load_dotenv 把 .env 灌进了 os.environ),
    #   否则"根是默认值"这个前提在真机上不成立 → 永远红的假失败。
    for var in ("VRSTAFF_DATA_DIR", *DERIVED_FIELDS):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(_env_file=None, MODELS_DIR="D:/keep-me/models")
    assert settings.MODELS_DIR == "D:/keep-me/models"

    # ⭐ 另一条也得成立: 显式设的**派生字段**也不能被默认值盖掉
    settings2 = Settings(
        _env_file=None, BM25_INDEX_PATH="D:/keep-me/bm25.pkl"
    )
    assert settings2.BM25_INDEX_PATH == "D:/keep-me/bm25.pkl"


# ========== E5: .env 里不许留被数据根覆盖的死配置 ==========


def test_env_file_has_no_dead_data_root_paths():
    """⭐ .env 显式设了数据根 → 那 4 条派生路径在 .env 里是**死配置**。

    为什么必须清掉 (而不是"留着也无妨"):
      1. **误导**: 改 .env 里那几行以为改了路径, 实际被根重算 ——
         而"以为改了"正是排障时最花时间的假设。
      2. **危险**: 那些行的默认值指向 D:/vrstaff-data —— 会复位的 USB 外接盘。
         谁在另一台机器上照抄 .env, 运行时数据就落到那块盘上,
         而本机在 C: —— 两台机器行为不一致, 且**没有任何报错**。

    ⚠️ 只查"数据根相关的死配置", 不查所有 D: ——
      CODE_REPO_PATH 指向 D:\\kd-codeplace 是**代码仓库**(诊断 Agent 的
      code_search 工具要读它), 它不是数据根派生路径, 不受根覆盖。
    """
    env_values = _env_values()
    root = env_values.get("VRSTAFF_DATA_DIR")
    if not root:
        # .env 没设根 → 那 4 条路径**不是**死配置(各自生效), 本条不适用
        return

    dead = ("MODELS_DIR", "BM25_INDEX_PATH", "UPLOAD_DIR", "WORKSPACE_DIR")
    offenders = [k for k in dead if k in env_values]
    assert not offenders, (
        f".env 里显式设了 VRSTAFF_DATA_DIR={root!r}, 于是这几条是死配置"
        f"(会被 config._derive_runtime_paths 重算, 改了不生效): {offenders}。"
        "清理: python scripts/dev/prune_env_dead_paths.py"
    )

    # 顺带守住"别再往回加": 数据根相关的路径值不该出现在 .env 里
    for key in dead:
        value = env_values.get(key)
        if value and "vrstaff-data" in value:
            raise AssertionError(f"{key} 仍指向数据根路径: {value!r}")


# ========== 结构守卫 4: compose 不得再有裸的 D: 挂载源 ==========


def test_compose_uses_data_root_variable():
    """compose 的 bind mount 源必须走 ${VRSTAFF_DATA_DIR:-...}, 不得写死 D:。"""
    compose_file = REPO_ROOT / "docker" / "docker-compose.yml"
    assert compose_file.exists(), f"找不到 compose 文件: {compose_file}"

    offenders = []
    for lineno, line in enumerate(
        compose_file.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if "D:/vrstaff-data" in line and "VRSTAFF_DATA_DIR" not in line:
            offenders.append(f"{lineno}: {stripped}")

    assert not offenders, (
        "compose 里仍有写死数据根的挂载源(会与后端的数据根分裂):\n"
        + "\n".join(offenders)
    )


# ========== 结构守卫 5: start.sh 必须 export 数据根 ==========


def test_start_script_exports_data_root():
    """start.sh 必须 export VRSTAFF_DATA_DIR, 否则 compose 与后端各用各的默认值。"""
    start_sh = REPO_ROOT / "start.sh"
    assert start_sh.exists(), f"找不到 start.sh: {start_sh}"

    source = start_sh.read_text(encoding="utf-8")
    assert "export VRSTAFF_DATA_DIR" in source, (
        "start.sh 必须 export VRSTAFF_DATA_DIR —— "
        "compose 用它做 bind mount, 后端用它派生路径, 少 export 一次就是分裂脑"
    )

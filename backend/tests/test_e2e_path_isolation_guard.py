"""
================================================================
守卫: E2E 两进程之间不许出现"路径各写一份"
================================================================

背景 —— E2E 同时跑着**两个进程**:

  · 被测进程: uvicorn 子进程, 它的 env 由 `tests_e2e/conftest.py` 注入
    (SQLITE_PATH / UPLOAD_DIR / CHECKPOINT_DB_PATH / BM25_INDEX_PATH
     全部指向 pytest 临时目录)
  · 测试进程: pytest 本体, 它的 env 来自 backend/.env 与调用方环境变量

于是"被测进程把文件写在哪"与"测试进程认为文件在哪"**可能不是同一处**。
本目录已经因此踩过两次:

  1. SQLite 版: 用例用自己进程的 `settings.SQLITE_PATH` 去改库 → 改的是
     **生产库**, 而被测进程根本不知道 → 断言红了, 看着像权限缺陷
     (见 tests_e2e/test_e2e_fullstack.py 里那段注释)
  2. BM25 版: 用例用自己进程的 `settings.BM25_INDEX_PATH` 读索引 →
     读到**生产索引**(断言照样过 = 假绿, 而且碰了生产数据),
     或两条路径不一致时直接 FileNotFoundError

⭐ 同一个坑在同一个文件里踩了两次(第一次修了 SQLite, 没顺手修 BM25),
所以这里不是加注释, 而是加**能测出来的守卫**:

  · 规则一: tests_e2e 下不许出现 `settings.<路径字段>` 形式的访问
  · 规则二: 隔离路径在 conftest 里**只算一次**, 子进程 env 与 fixture
    暴露的权威路径必须引用同一个变量(单一真相源)

为什么规则一用 AST 而不是字符串扫描: 用例里有一大段**注释**正是拿
`settings.SQLITE_PATH` 当反面教材讲坑的, 字符串扫描会误报。
AST 只看真实代码, 注释进不来。
================================================================
"""

import ast
from pathlib import Path

from tests import _e2e_isolation

E2E_DIR = Path(__file__).resolve().parents[1] / "tests_e2e"

#: 不许从"测试进程自己的 settings"里取的路径字段。
#: 这些字段在**被测进程**里指向隔离目录, 在**测试进程**里指向 .env 派生
#: 的位置(很可能是生产) —— 两个进程两个答案, 取到哪边都可能错。
FORBIDDEN_SETTINGS_FIELDS = frozenset(
    {
        "BM25_INDEX_PATH",
        "SQLITE_PATH",
        "UPLOAD_DIR",
        "CHECKPOINT_DB_PATH",
    }
)


def _e2e_sources() -> list[Path]:
    return sorted(p for p in E2E_DIR.glob("*.py") if p.is_file())


def _parsed(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_e2e_dir_exists():
    """前置: 目录还在。守卫本身写错路径时要能立刻发现, 而不是"扫了 0 个文件"。"""
    assert E2E_DIR.is_dir(), f"tests_e2e 目录不存在: {E2E_DIR}"
    assert _e2e_sources(), f"tests_e2e 下没有 .py 文件: {E2E_DIR}"


def test_e2e_never_reads_paths_from_own_process_settings():
    """⭐ 规则一: tests_e2e 里不许用自己进程的 settings.<路径字段>。

    这正是 BM25 两条用例踩过的坑: 测试进程读自己 settings 里的路径,
    与被测进程写的路径不一致 —— 不一致时红, 一致但指向生产时**假绿**。
    """
    offenders: list[str] = []
    for path in _e2e_sources():
        for node in ast.walk(_parsed(path)):
            if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_SETTINGS_FIELDS:
                offenders.append(f"{path.name}:{node.lineno} -> .{node.attr}")

    assert not offenders, (
        "tests_e2e 里出现了对**测试进程自己** settings 的路径字段访问:\n  "
        + "\n  ".join(offenders)
        + "\n\nE2E 是两个进程, 被测进程的路径由 tests_e2e/conftest.py 注入, "
        "测试进程自己 settings 里的那个位置不同(常是生产)。\n"
        "要读写被测进程写出的文件, 一律用 e2e_server fixture 暴露的权威路径:\n"
        "  e2e_server.bm25_index_path / e2e_server.sqlite_path / ...\n"
        "参考正例: tests_e2e/test_e2e_fullstack.py 的 T6 / T7。"
    )


def test_conftest_exposes_authoritative_paths():
    """规则二之一: e2e_server fixture 必须把权威路径暴露出来。

    没有它, 用例就只能退回"读自己进程的 settings" —— 也就是回到坑里。
    """
    conftest = E2E_DIR / "conftest.py"
    assert conftest.is_file(), f"缺少 {conftest}"
    tree = _parsed(conftest)

    exposed: set[str] = set()
    empty_valued: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "SimpleNamespace"):
            continue
        for kw in node.keywords:
            if not kw.arg:
                continue
            exposed.add(kw.arg)
            # ⚠️ 光有字段名不够: 值写 None / 常量空串也算"没暴露"。
            #   (实测踩过: 把 str(bm25_index) 改成 None, 字段名还在,
            #    只查名字的守卫全绿 —— 用例拿到 None 才会炸在别处。)
            if isinstance(kw.value, ast.Constant) and kw.value.value in (None, "", 0):
                empty_valued.append(kw.arg)

    required = {"bm25_index_path", "sqlite_path", "checkpoint_db_path", "upload_dir"}
    missing = required - exposed
    assert not missing, (
        f"e2e_server 命名空间缺少权威路径字段: {sorted(missing)}\n"
        f"实际暴露: {sorted(exposed)}\n"
        "用例要读被测进程写出的文件, 只能靠这些字段 —— "
        "否则会退回读自己进程的 settings(见上面那条规则)。"
    )
    assert not empty_valued, (
        f"e2e_server 命名空间里的权威路径字段被写成了空值: {sorted(empty_valued)}\n"
        "字段名在但值是 None/空串 = 实际上没有暴露权威路径。"
    )


def test_conftest_isolation_paths_have_single_source():
    """⭐ 规则二之二: 隔离路径**只算一次**, env 与暴露值引用同一个变量。

    为什么要这条: 如果一边写 `"BM25_INDEX_PATH": str(tmp_dir / "bm25_index.pkl")`,
    一边又把别的路径写进命名空间, 两处就会**各自漂移** —— 而这类漂移
    极难被发现: 测试与被测进程各读各的, 却都"看起来正常"。

    ⭐ 切片 2: 隔离的实现搬到了 `tests_e2e/_isolated_server.py`
    （默认包那个进程与「临时 HR 包」那个进程共用同一份）⇒ 扫的位置跟着搬,
    **性质不变**。

    判据: 隔离实现里 "bm25_index.pkl" 字面量**只出现一次**(定义处),
    且 env 注入与命名空间暴露最终指向**同一个 paths key**。
    """
    source = _e2e_isolation.source_text()
    count = source.count(chr(34) + "bm25_index.pkl" + chr(34))
    assert count == 1, (
        f"隔离实现里 {chr(34)}bm25_index.pkl{chr(34)} 字面量出现了 {count} 次 —— "
        "隔离路径必须只算一次(单一真相源), 否则 env 与暴露值会各自漂移。"
    )

    tree = _e2e_isolation.parsed()

    # env 注入的那一项
    env_value = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=False):
            if isinstance(key, ast.Constant) and key.value == "BM25_INDEX_PATH":
                env_value = value
                break
        if env_value is not None:
            break

    assert env_value is not None, "隔离实现里找不到 BM25_INDEX_PATH 的 env 注入"
    assert isinstance(env_value, ast.Call) and isinstance(env_value.func, ast.Name), (
        "BM25_INDEX_PATH 的 env 值不是直接调用, 形态变了请重新审视本守卫"
    )
    assert env_value.func.id == "str", (
        f"BM25_INDEX_PATH 的 env 值期望是 str(...), 实际是 {env_value.func.id}(...)"
    )
    # ⭐ env 侧取的是 `paths["bm25_index_path"]` ⇒ 记住那个 key
    env_key = _e2e_isolation.paths_key_of(env_value.args[0], tree)
    assert env_key is not None, (
        "BM25_INDEX_PATH 的 env 值不是 paths 里的某一条（形状变了请重新审视本守卫）"
    )

    # 命名空间暴露的那一项（在 conftest 里）
    conftest = E2E_DIR / "conftest.py"
    conftest_tree = _parsed(conftest)
    ns_value = None
    for node in ast.walk(conftest_tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "SimpleNamespace"):
            continue
        for kw in node.keywords:
            if kw.arg == "bm25_index_path":
                ns_value = kw.value
    assert ns_value is not None, "命名空间里没有 bm25_index_path"
    assert isinstance(ns_value, ast.Call) and isinstance(ns_value.func, ast.Name), (
        "bm25_index_path 的值不是直接调用, 形态变了请重新审视本守卫"
    )
    assert ns_value.func.id == "str", (
        f"bm25_index_path 期望是 str(...), 实际是 {ns_value.func.id}(...)"
    )
    assert isinstance(ns_value.args[0], ast.Name), "bm25_index_path 的值不是单一变量"

    # ⭐ 两边追到 `paths` 之后必须是**同一个 key**
    #   （命名空间侧多一层变量：bm25_index = paths["bm25_index_path"]）
    ns_key = _e2e_isolation.paths_key_of(ns_value.args[0], conftest_tree)
    assert ns_key is not None, (
        "命名空间暴露的 bm25_index_path 不是 paths 里的某一条（形状变了请重新审视本守卫）"
    )
    assert ns_key == env_key, (
        f"env 注入的是 paths[{env_key!r}], 命名空间暴露的是 paths[{ns_key!r}] —— "
        "两者必须是同一条, 否则测试与被测进程会指向不同的文件"
    )


def test_fullstack_bm25_cases_use_authoritative_path():
    """BM25 两条用例必须用 e2e_server.bm25_index_path。

    单独拎一条出来: 规则一是"不许用 settings", 但**不许用 A**不等于
    **必须用 B** —— 万一有人改成从别处随手取路径, 规则一抓不到。
    """
    target = E2E_DIR / "test_e2e_fullstack.py"
    assert target.is_file(), f"缺少 {target}"
    tree = _parsed(target)

    hits = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == "bm25_index_path"
        and isinstance(node.value, ast.Name)
        and node.value.id == "e2e_server"
    ]
    assert len(hits) >= 2, (
        f"只找到 {len(hits)} 处 e2e_server.bm25_index_path 引用 —— "
        "BM25 的两条用例(T6 可达性 / T7 不覆盖旧索引)都该用权威路径。"
    )


# ==================================================================
# 批次 7-H: 数据根必须显式设成隔离目录 (2026-10-22 实测出来的坑)
# ==================================================================


def _env_dict_nodes(tree: ast.Module) -> list[ast.Dict]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.Dict)]


def test_e2e_env_sets_isolated_data_root():
    """⭐⭐ E2E 的 env **必须**显式设 `VRSTAFF_DATA_DIR` = 临时目录。

    为什么这是硬要求 (2026-10-22 实测, 不是推演):
      `config._derive_runtime_paths` 的契约是"根被显式设置 → 根是整棵树的权威,
      6 条派生路径一律按根重算, **不管它们自己有没有被单独设置过**"。
      而 `backend/.env` 里通常钉着根 ⇒ 子进程读到 .env 后根就是显式的
      ⇒ conftest 注入的那 4 条隔离路径**逐条被覆盖** ⇒ E2E 写的是
      **生产库与生产 BM25 索引**。

      实测(注入 tmp 路径后再读 settings):
        SQLITE_PATH = C:/vrstaff-data/sqlite/conversations.db   ← 生产

    变红方式: 从隔离实现的 env 字典里删掉 "VRSTAFF_DATA_DIR" 那一行。
    """
    # ⭐ 切片 2: env 的**构造**搬到了 `tests_e2e/_isolated_server.py`
    keys = _e2e_isolation.env_dict_keys()

    assert "VRSTAFF_DATA_DIR" in keys, (
        "E2E 的 env 里没有 VRSTAFF_DATA_DIR —— "
        "backend/.env 里的数据根会显式生效, 于是隔离的路径"
        "全部被按根重算掉, E2E 直接写生产库。"
    )


def test_e2e_env_sets_all_derived_paths():
    """根显式时, 6 条派生路径全部按根重算 —— 所以它们**必须**都指向隔离目录。

    `WORKSPACE_DIR` 与 `MODELS_DIR` 尤其关键: 这两条没注入时,
    在本机会落到默认的 `D:/vrstaff-data/...` —— 那是**迁移前的旧副本**,
    所在的那块盘每 16 秒复位一次(见 AGENTS.md 存储层事故), 读它会挂死。
    """
    # ⭐ 切片 2: env 的**构造**搬到了 `tests_e2e/_isolated_server.py`
    keys = _e2e_isolation.env_dict_keys()

    missing = {
        "VRSTAFF_DATA_DIR",
        "SQLITE_PATH",
        "UPLOAD_DIR",
        "CHECKPOINT_DB_PATH",
        "BM25_INDEX_PATH",
        "WORKSPACE_DIR",
        "MODELS_DIR",
    } - keys
    assert not missing, (
        f"E2E 的 env 缺少这些隔离路径: {sorted(missing)}\n"
        "根一旦显式设置, 这些路径会**按根重算** —— 不显式写出来的话, "
        "它们会落到 config 的默认值(本机是 D:/vrstaff-data/... , "
        "那块盘是迁移前的旧副本且每 16 秒复位一次)。"
    )


def test_e2e_injected_paths_land_under_the_isolated_root(tmp_path):
    """⭐ 行为级: 用**真的** `Settings` 解析一遍 E2E 注入的那批环境变量,
    断言 6 条路径**全部**落在隔离数据根下。

    为什么必须行为级: AST 断言只能证明"conftest 里写了这些键",
    证明不了"config 解析出来的就是这些" —— 而真正的失效形态恰恰是
    "键写了, 却被数据根重算掉了"(实测: 注入的 tmp 路径被 .env 的根覆盖成生产)。
    ⇒ 这条用真配置跑一遍, 覆盖掉整个派生规则。

    变红方式: 把注入值改成一个不在根下面的路径(如 C:/somewhere/else)。
    """
    from app.config import Settings

    root = tmp_path / "e2e_server"
    (root / "sqlite").mkdir(parents=True)
    (root / "packs" / "it_support").mkdir(parents=True)
    injected = {
        "VRSTAFF_DATA_DIR": str(root),
        "SQLITE_PATH": str(root / "sqlite" / "conversations.db"),
        "UPLOAD_DIR": str(root / "uploads"),
        "CHECKPOINT_DB_PATH": str(root / "sqlite" / "checkpoints.db"),
        # ⭐ BM25 索引按包分（规约决策 47）：<root>/packs/<pack_id>/bm25_index.pkl
        "BM25_INDEX_PATH": str(root / "packs" / "it_support" / "bm25_index.pkl"),
        "WORKSPACE_DIR": str(root / "workspace"),
        "MODELS_DIR": str(root / "models"),
    }

    resolved = Settings(**injected)

    root_resolved = Path(injected["VRSTAFF_DATA_DIR"]).resolve()
    for field in (
        "SQLITE_PATH",
        "UPLOAD_DIR",
        "CHECKPOINT_DB_PATH",
        "BM25_INDEX_PATH",
        "WORKSPACE_DIR",
        "MODELS_DIR",
    ):
        value = Path(getattr(resolved, field)).resolve()
        assert value.is_relative_to(root_resolved), (
            f"{field} 解析到隔离数据根之外: {value} (根={root_resolved})\n"
            "⇒ E2E 会写到生产位置 —— 这正是 2026-10-22 查出来的那个坑。"
        )
        # ⭐ 还要**逐条相等**: 只判"在根下面"太弱 —— 派生规则改了位置
        #   (比如把 BM25 从 <root>/sqlite/ 挪到 <root>/) 照样是"在根下",
        #   但 conftest 造出来的目录布局就与 config 对不上了 ⇒ E2E 的
        #   权威路径与被测进程实际写入的位置会错位。
        assert value == Path(injected[field]).resolve(), (
            f"{field} 解析成 {value}, 但 E2E 注入/暴露的是 {injected[field]}\n"
            "⇒ conftest 的目录布局与 config 的派生规则不一致 —— "
            "测试与被测进程会指向不同的文件。"
        )


def test_e2e_models_dir_is_not_hardcoded_to_a_legacy_path():
    """模型目录必须**从环境变量**解析, 不许硬编码某个盘的数据路径。

    背景: 本机 D:/vrstaff-data 里留着迁移前的旧副本(~18GB), 而那块盘
    每 16 秒复位一次 —— 读它会表现为"永不返回", 不是抛异常。
    ⇒ E2E 一旦硬编码到那儿, 就是 42 分钟的挂死(2026-10-22 首跑实测)。

    ⭐ 用 AST 而不是字符串扫描: conftest 里有一大段**注释**正是拿这条坑
    当反面教材讲(里面就写着那个生产路径), 字符串扫描会把注释当成硬编码。
    AST 只看真实的字符串字面量, 注释进不来。

    ⭐ 切片 2: 模型目录的**解析**搬到了 `tests_e2e/_isolated_server.py`
    ⇒ **两个文件都要扫**（conftest 是消费方, 隔离实现才是解析处）。
    """
    offenders: list[str] = []
    for path in (E2E_DIR / "conftest.py", _e2e_isolation.ISOLATION_SOURCE):
        tree = _parsed(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if "vrstaff-data" in node.value:
                    offenders.append(f"{path.name}:{node.lineno} -> {node.value!r}")

    assert not offenders, (
        "E2E 隔离实现里硬编码了数据路径:\n  " + "\n  ".join(offenders) + "\n"
        "模型目录必须从环境变量(E2E_MODELS_DIR / MODELS_DIR / "
        "<VRSTAFF_DATA_DIR>/models)解析, 否则会读到迁移前的旧副本。"
    )



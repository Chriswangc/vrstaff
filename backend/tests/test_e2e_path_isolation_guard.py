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

    为什么要这条: 如果 conftest 里一边写 `"BM25_INDEX_PATH": str(tmp_dir / "bm25_index.pkl")`,
    一边又把别的路径写进命名空间, 两处就会**各自漂移** —— 而这类漂移
    极难被发现: 测试与被测进程各读各的, 却都"看起来正常"。

    判据: 文件里 "bm25_index.pkl" 字面量**只出现一次**(定义处),
    子进程 env 与命名空间两处都引用那个变量。
    """
    conftest = E2E_DIR / "conftest.py"
    source = conftest.read_text(encoding="utf-8")

    assert source.count('"bm25_index.pkl"') == 1, (
        "conftest.py 里 \"bm25_index.pkl\" 字面量出现了 "
        f"{source.count(chr(34) + 'bm25_index.pkl' + chr(34))} 次 —— "
        "隔离路径必须只算一次(单一真相源), 否则 env 与暴露值会各自漂移。"
    )

    tree = _parsed(conftest)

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

    assert env_value is not None, "conftest.py 里找不到 BM25_INDEX_PATH 的 env 注入"
    assert isinstance(env_value, ast.Call) and isinstance(env_value.func, ast.Name), (
        "BM25_INDEX_PATH 的 env 值不是直接调用, 形态变了请重新审视本守卫"
    )
    assert env_value.func.id == "str", (
        f"BM25_INDEX_PATH 的 env 值期望是 str(...), 实际是 {env_value.func.id}(...)"
    )
    assert isinstance(env_value.args[0], ast.Name), "BM25_INDEX_PATH 的 env 值不是单一变量"
    env_var_name = env_value.args[0].id

    # 命名空间暴露的那一项
    ns_value = None
    for node in ast.walk(tree):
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

    assert ns_value.args[0].id == env_var_name, (
        f"env 注入用的是 {env_var_name}, 命名空间暴露用的是 {ns_value.args[0].id} —— "
        "两者必须是同一个变量, 否则测试与被测进程会指向不同的文件"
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

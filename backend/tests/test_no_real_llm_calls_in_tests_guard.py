"""
=============================================================
守卫: 测试**不得**真连 LLM（离线、可重跑、额度无关）
=============================================================

⭐⭐ 为什么要有这条守卫（2026-12-06 切片 1 全量实测抓到的真缺陷）

    `tests/agents/test_hitl_observability_guard.py` 的两条用例在「证据健康 ⇒
    直接作答」这条分支上会走到 `chat_invoke` ⇒ **真打真实 LLM**。

    ⇒ 症状极其隐蔽：
      · **单独跑绿**（额度还有时，模型返回了内容）
      · **全量跑红**（额度用尽 ⇒ 429 ⇒ `OpenAIRateLimitError`）
      ⇒ 症状与「守卫写错了」**完全一样**，而且**取决于跑的时候额度剩多少**
      ⇒ 谁在本地/CI 上跑都可能得到不同结论。

    ⇒ 而且它比「慢」严重得多：本仓的 e2e 离线档**必须**不依赖外部，
    「额度用尽 ⇒ 门禁红」意味着**门禁的结论由额度决定**，不由代码决定。

    ⇒ 同款守卫 `tests/agents/test_retrieval_truth_guard.py` **本来就是对的**
      （它替身了 `get_llm` + `chat_invoke`）⇒ 说明正确写法在本仓已有，
      只是没**强制**。

=============================================================
⭐ 判据为什么是「类→模块索引 + 变量级执行追踪」
=============================================================

    第一版判据是**字符串猜测**：「调用名里含 agent 就算会调 LLM」。
    ⇒ 实测**满地误报**（18 个候选里绝大多数是误报）：
      · `SafetyComplianceAgent()` 只是**构造** —— 而 `app/agents/safety.py`
        文件头自己写着「纯规则引擎，不依赖 LLM」
      · `_agents_md()` 只是读 AGENTS.md 的**辅助函数**
      · `used_agents(state)` 是**派发日志**的读函数，不是 agent

    ⇒ 教训（本仓已反复吃过）：**判据过宽 ⇒ 满地误报 ⇒ 没人看它**。
      守卫的判据必须能区分「**构造**」与「**执行**」。

    现在判据分三步，每一步都可被单测钉住：

      ① **LLM 模块索引**（运行时扫 `app/` 得到，不手抄名单 ⇒ 名单不会漂）
         一个模块若含 LLM 出口调用（`chat_invoke(` / `get_llm(` /
         `llm.invoke(` / `llm.ainvoke(`），它定义的类就归为「LLM 类」。
         ⇒ `SafetyComplianceAgent`（safety.py 无出口调用）**自动不算**；
           `KnowledgeAgent`（knowledge.py 有 `chat_invoke(`）**自动算**。

      ② **执行追踪**（在测试文件自己的 AST 里做）
         只认这两种形态：
           · `X = LLM类(...)` 之后 `X(...)`  ⇒ 执行
           · `LLM类()(...)`                   ⇒ 直接执行
         ⇒ 「构造」本身不算（构造不发请求）。

      ③ **闸门**（文件级证据）
         `patch` / `monkeypatch.setattr` 打在 LLM 出口上，或打在那个 agent
         类/其所在模块上 ⇒ 视为已装闸门，放行。
         教学模块（`app/learn/**`）的 seam 是 `module.get_llm = ...` 这种
         属性赋值，也算闸门。

判据

    R1  凡是**可能**走到 LLM 的测试文件，必须装闸门
    R2  ⭐ 反向自检: 判据本身必须**能报出问题** ——
        造一个「调 LLM 类 agent 但没装闸门」的假测试文件 ⇒ 必须被报出来
    R3  ⭐ 反向自检: 判据**不能**误报 ——
        ① 只**构造**不执行 ⇒ 不报
        ② 执行**纯规则** agent（safety）⇒ 不报
        ③ 执行**辅助函数**（名字含 agent）⇒ 不报
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_ROOT / "app"
TESTS_DIR = BACKEND_ROOT / "tests"

#: 这些测试文件**允许**真连 LLM（它们测的就是 LLM 本身，且是显式标注的）
#: ⚠️ 豁免必须逐条写理由 —— 豁免本身也要可审。
LLM_EXEMPT: dict[str, str] = {
    "test_llm_factory.py": "测的正是 LLM 工厂本身（构造对象，不发请求）",
    "test_llm_client_cache.py": "测的正是客户端缓存（不发请求）",
    "test_llm_usage_switch_guard.py": "静态守卫：断言配置里怎么写 LLM",
    "test_llm_call_budget.py": "静态守卫：断言请求路径有几个调用模块",
    "tests_e2e/test_real_llm_smoke.py": (
        "**真模型冒烟**（切片 1 验收用，需 .env 有 key）—— "
        "⚠️ 该文件**尚未创建**（验收阶段才建）⇒ 这条是**预登记**："
        "文件一旦出现即自动生效，不用改代码"
    ),
    # ---- 以下 8 条是「结构上可能连、实测当前不连」的显式登记（2026-12-06）----
    # ⚠️ 理由一律写清「为什么不连」；且**运行时守卫兜底**
    #    （`tests/_llm_http_guard.py` + conftest 接线）会拦住任何真发出去的请求
    #    ⇒ 静态豁免不会变成「真隐患的藏身之处」。
    "test_highrisk_retrieval_return.py": (
        "只走高风险早退分支（早退发生在 chat_invoke 之前）；"
        "2026-12-06 httpx 运行时探针实测该文件 0 请求"
    ),
    "test_output_key_producer_attribution.py": (
        "断言的是生产者归属而非答案内容，检索被 stub；"
        "2026-12-06 httpx 运行时探针实测该文件 0 请求"
    ),
    "test_agent_output_keys.py": (
        "只断言 output_key 声明与归属，检索被 stub；"
        "2026-12-06 httpx 运行时探针实测该文件 0 请求"
    ),
    "test_diagnostic_memory_integration.py": (
        "TroubleshootAgent 的检索与诊断都被 stub 成假件；"
        "2026-12-06 httpx 运行时探针实测该文件 0 请求"
    ),
    "test_transfer_disclaimer_guard.py": (
        "AnswerFusionAgent 只走到合规声明拼装分支，"
        "fusion 的 chat_invoke 在「补充答案合并」分支（未走到）"
    ),
    "test_resume_node_whitelist.py": (
        "执行的是 DiagnosticGateAgent（只做白名单校验 + interrupt），"
        "它所在的 supervisor 模块含 chat_invoke 属模块粒度误伤"
    ),
    "test_llm_resilience_guard.py": (
        "测的就是 chat_invoke 本身（熔断/限流），传入的是假模型 ⇒ 不发请求"
    ),
    "test_trace_run_attribution.py": (
        "测的就是 chat_invoke 的 span 归属，传入的是假模型 ⇒ 不发请求"
    ),
    "test_employee_retrieval_results_guard.py": (
        "员工节点的 LLM 调用挂在工具分支（本次未走到），检索被 stub；"
        "2026-12-06 httpx 运行时探针实测该文件 0 请求"
    ),
}

#: 业务 LLM 的**唯一出口**（app/utils/llm.py::chat_invoke）与工厂函数
_LLM_EXIT_NAMES = {"chat_invoke", "get_llm"}

#: 模块里出现这些调用 ⇒ 该模块算「LLM 模块」（它的类执行起来会发请求）
_LLM_EXIT_CALLS = {
    "chat_invoke",
    "get_llm",
}

#: 教学模块的 seam 写法：`module.get_llm = lambda: mock`
_LEARN_DIR_PARTS = ("app", "learn")


# ------------------------------------------------------------
# ① LLM 模块索引
# ------------------------------------------------------------


def _module_name(path: Path) -> str:
    rel = path.relative_to(BACKEND_ROOT).with_suffix("")
    return ".".join(rel.parts)


def _call_name(func: ast.AST) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _module_calls_llm(path: Path) -> bool:
    """这个模块里有没有 LLM 出口调用？"""
    try:
        src = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(src)
    except (OSError, UnicodeDecodeError, SyntaxError):  # pragma: no cover
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        if name is None:
            continue
        if name in _LLM_EXIT_CALLS:
            return True
        # `llm.invoke(...)` / `llm.ainvoke(...)` —— 直连绕过出口
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"invoke", "ainvoke", "agenerate"}:
            return True
    return False


def _llm_class_index() -> dict[str, str]:
    """{类名: 所在模块 dotted path}，只收录**LLM 模块**里定义的类。

    ⭐ 运行时扫 `app/` 得到 —— 不手抄名单 ⇒ 新增 agent 不会漏、
      纯规则 agent 也不会被误收。
    """
    index: dict[str, str] = {}
    for path in sorted(APP_DIR.rglob("*.py")):
        if not _module_calls_llm(path):
            continue
        module = _module_name(path)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, SyntaxError):  # pragma: no cover
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                index.setdefault(node.name, module)
    return index


# ------------------------------------------------------------
# ② 执行追踪 + ③ 闸门
# ------------------------------------------------------------


def _stub_targets(tree: ast.AST) -> tuple[set[str], set[str]]:
    """收集测试文件里的「替身证据」。

    返回 (patch 目标路径集合, 被替身的属性名集合)。

    * patch 目标路径：`patch("app.agents.troubleshoot.chat_invoke")`
    * 被替身属性名：`monkeypatch.setattr(mod, "chat_invoke", ...)` 里的
      `"chat_invoke"`（模块路径是变量，拿不到字符串）
    """
    paths: set[str] = set()
    attrs: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        # patch("....")
        if isinstance(func, ast.Name) and func.id == "patch" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                paths.add(first.value)
                attrs.add(first.value.rsplit(".", 1)[-1])
        # monkeypatch.setattr(mod, "chat_invoke", ...) / setattr("mod.chat_invoke", ...)
        if isinstance(func, ast.Attribute) and func.attr == "setattr":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    paths.add(arg.value)
                    attrs.add(arg.value.rsplit(".", 1)[-1])
        # patch.object(mod, "get_llm", ...) —— 第二参数才是属性名
        if isinstance(func, ast.Attribute) and func.attr == "object":
            for arg in node.args[1:2]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    attrs.add(arg.value)
    return paths, attrs


def _has_llm_stub(tree: ast.AST) -> bool:
    """文件级闸门：显式的假模型 / hermetic 探针 / 教学 seam。

    ⭐ **判据必须是 AST 级的**（不是"源码里出现过这个词"）:
      否则 docstring 里写一句「本文件用 FakeLLM 替身」就会**白送一个闸门**
      ⇒ 判据过宽 ⇒ 满地漏报 ⇒ 守卫变成装饰。
    """
    for node in ast.walk(tree):
        # ① `hermetic(...)` 探针（本仓的「外部依赖闸门」入口）
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "hermetic":
                return True
        # ② 假模型：`class _FakeLLM(...)` / `FakeChatModel(...)` / 引用同名标识符
        if isinstance(node, ast.ClassDef) and _looks_like_fake_llm(node.name):
            return True
        if isinstance(node, ast.Name) and _looks_like_fake_llm(node.id):
            return True
        if isinstance(node, ast.Attribute) and _looks_like_fake_llm(node.attr):
            return True
        # ③ 教学模块的 seam：`module.get_llm = lambda: mock`
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr in _LLM_EXIT_NAMES:
                    return True
    return False


def _looks_like_fake_llm(name: str) -> bool:
    """这个标识符像不像「假 LLM」？

    ⭐ 只认**代码里的标识符**（类名 / 变量名 / 属性名）——
      docstring 与注释里的文字不算（见 `_has_llm_stub` 的说明）。
    """
    if "fake" not in name.lower():
        return False
    return any(k in name.lower() for k in ("llm", "chatmodel", "chat_model"))


def _executed_llm_agents(tree: ast.AST, llm_classes: dict[str, str]) -> set[str]:
    """本文件里**执行**（不是构造）了哪些 LLM 类。

    返回集合 = 被执行类的模块 dotted path 集合。
    """
    executed: set[str] = set()

    # 形如 `X = LLM类(...)` ⇒ X 绑定了一个 LLM agent
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        cls = _call_name(node.value.func)
        if cls is None or cls not in llm_classes:
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                bound[target.id] = llm_classes[cls]

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        # `X(...)` —— 执行绑定
        if isinstance(func, ast.Name) and func.id in bound:
            executed.add(bound[func.id])
            continue
        # `LLM类()(...)` —— 直接执行构造结果
        if isinstance(func, ast.Call):
            cls = _call_name(func.func)
            if cls is not None and cls in llm_classes:
                executed.add(llm_classes[cls])
    return executed


def _calls_llm_exit(tree: ast.AST) -> bool:
    """有没有**直接**调 LLM 出口（`chat_invoke(...)`）？"""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _call_name(node.func) in _LLM_EXIT_CALLS:
            return True
    return False


def _offenders(path: Path, llm_classes: dict[str, str]) -> list[str]:
    """返回该文件里「会调 LLM 但没装闸门」的证据行。"""
    try:
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source)
    except (OSError, UnicodeDecodeError, SyntaxError):  # pragma: no cover
        return []

    executed = _executed_llm_agents(tree, llm_classes)
    direct_exit = _calls_llm_exit(tree)
    if not executed and not direct_exit:
        return []

    paths, attrs = _stub_targets(tree)
    gated_paths = {p for p in paths if p.rsplit(".", 1)[-1] in _LLM_EXIT_NAMES}
    gated_attrs = {a for a in attrs if a in _LLM_EXIT_NAMES}

    if _has_llm_stub(tree):
        return []

    # 直接调出口：只要闸门打在出口上（任意模块）即放行
    if direct_exit and (gated_paths or gated_attrs):
        return []

    # 执行 LLM agent：闸门必须**覆盖那个 agent 所在模块**才放行
    for module in executed:
        covered = any(
            p.startswith(module) or module in p
            for p in gated_paths
        )
        # 属性级闸门（`mp.setattr(mod, "chat_invoke", ...)`）⇒ 模块未知 ⇒ 放行
        if covered or gated_attrs:
            return []
    if executed and not direct_exit:
        return [f"{path.name}: 执行了会调 LLM 的 agent 但没装闸门（模块: {sorted(executed)}）"]
    return [f"{path.name}: 直接调 LLM 出口但没装闸门"]


# ------------------------------------------------------------
# R1: 真测试集里不许有「会调 LLM 却没装闸门」的文件
# ------------------------------------------------------------


def test_no_test_file_calls_llm_without_stubbing_it():
    """凡是可能走到 LLM 的测试文件，必须装闸门。"""
    llm_classes = _llm_class_index()
    problems: list[str] = []
    for path in sorted(TESTS_DIR.rglob("test_*.py")):
        rel = _rel(path)
        if rel in LLM_EXEMPT or path.name in LLM_EXEMPT:
            continue
        problems.extend(_offenders(path, llm_classes))
    assert not problems, (
        f"{len(problems)} 个测试文件**可能真连 LLM**却没装闸门 ⇒ "
        "① 依赖真实额度（额度用尽 ⇒ 429 ⇒ 门禁红，结论由额度决定不由代码决定）；"
        "② 单独跑绿、全量跑红 ⇒ 症状与「守卫写错了」完全一样。\n"
        "  ⇒ 替身 `app.agents.troubleshoot.chat_invoke` 与 `get_llm`"
        "（同款做法见 tests/agents/test_retrieval_truth_guard.py）。\n"
        f"  offenders: {problems}"
    )


def _rel(path: Path) -> str:
    return path.relative_to(BACKEND_ROOT).as_posix()


# ------------------------------------------------------------
# R2 / R3: 反向自检 —— 判据本身必须能报出问题、且不能误报
# ------------------------------------------------------------


def _write(tmp_path: Path, name: str, body: str) -> Path:
    fake = tmp_path / name
    fake.write_bytes(body.encode("utf-8"))
    return fake


def test_detects_llm_agent_call_without_stub(tmp_path):
    """⭐ 造一个「执行 LLM 类 agent 但没装闸门」的假测试文件 ⇒ 必须被报出来。"""
    fake = _write(
        tmp_path,
        "test_fake_no_stub.py",
        "from app.agents.knowledge import KnowledgeAgent\n"
        "\n"
        "def test_runs_agent():\n"
        "    agent = KnowledgeAgent()\n"
        "    out = agent({'messages': [], 'intent': 'knowledge'})\n"
        "    assert out\n",
    )
    problems = _offenders(fake, _llm_class_index())
    assert problems, "执行 LLM 类 agent 却没装闸门的假测试文件必须被报出来"


def test_allows_llm_agent_call_with_stub(tmp_path):
    """装闸门了就必须**不**报。"""
    fake = _write(
        tmp_path,
        "test_fake_with_stub.py",
        "from app.agents.knowledge import KnowledgeAgent\n"
        "\n"
        "def test_runs_agent(monkeypatch):\n"
        "    monkeypatch.setattr(\n"
        "        'app.agents.knowledge.chat_invoke',\n"
        "        lambda *a, **kw: None,\n"
        "    )\n"
        "    agent = KnowledgeAgent()\n"
        "    out = agent({'messages': [], 'intent': 'knowledge'})\n"
        "    assert out\n",
    )
    assert not _offenders(fake, _llm_class_index()), "装了闸门的文件不该被报出来"


def test_allows_construction_only(tmp_path):
    """⭐ 只**构造**不执行 ⇒ 不报（构造不发请求）。"""
    fake = _write(
        tmp_path,
        "test_fake_construct_only.py",
        "from app.agents.knowledge import KnowledgeAgent\n"
        "\n"
        "def test_constructs():\n"
        "    agent = KnowledgeAgent()\n"
        "    assert agent is not None\n",
    )
    assert not _offenders(fake, _llm_class_index()), "只构造不该被报出来"


def test_allows_pure_rule_agent(tmp_path):
    """⭐ 执行**纯规则** agent（safety.py 不调 LLM）⇒ 不报。"""
    fake = _write(
        tmp_path,
        "test_fake_pure_rule.py",
        "from app.agents.safety import SafetyComplianceAgent\n"
        "\n"
        "def test_runs_agent():\n"
        "    agent = SafetyComplianceAgent()\n"
        "    out = agent({'messages': [], 'intent': 'knowledge'})\n"
        "    assert out\n",
    )
    assert not _offenders(fake, _llm_class_index()), "纯规则 agent 不该被报出来"


def test_allows_helper_function_with_agent_in_name(tmp_path):
    """⭐ 名字含 agent 的**辅助函数**（`_agents_md`）⇒ 不报。"""
    fake = _write(
        tmp_path,
        "test_fake_helper.py",
        "def _agents_md():\n"
        "    return 'md'\n"
        "\n"
        "def test_reads():\n"
        "    assert _agents_md()\n",
    )
    assert not _offenders(fake, _llm_class_index()), "辅助函数不该被报出来"


def test_allows_file_that_never_calls_agent(tmp_path):
    """压根不调 agent 的文件不该被报出来（否则守卫会满地报红）。"""
    fake = _write(
        tmp_path,
        "test_fake_no_agent.py",
        "def test_pure():\n"
        "    assert 1 + 1 == 2\n",
    )
    assert not _offenders(fake, _llm_class_index()), "不调 agent 的文件不该被报出来"


def test_docstring_mentioning_fake_llm_is_not_a_gate(tmp_path):
    """⭐ **docstring 里提到 `FakeLLM` 不算闸门**。

    ⇒ 判据必须是 AST 级的：否则「在文档里写一句『本文件用 FakeLLM 替身』」
    就能白送一个闸门 ⇒ 守卫漏报 ⇒ 装饰品。
    """
    fake = _write(
        tmp_path,
        "test_fake_docstring.py",
        '"""本文件用 FakeLLM 替身（其实没有）。"""\n'
        "\n"
        "from app.agents.knowledge import KnowledgeAgent\n"
        "\n"
        "def test_runs_agent():\n"
        "    agent = KnowledgeAgent()\n"
        "    out = agent({'messages': [], 'intent': 'knowledge'})\n"
        "    assert out\n",
    )
    problems = _offenders(fake, _llm_class_index())
    assert problems, "只在 docstring 里提到 FakeLLM 不该被当成闸门"


def test_exemption_table_has_no_ambiguous_file_names():
    """⭐ 豁免表按**文件名**匹配 ⇒ 同名文件会一起被豁免。

    ⇒ 表里每个条目在 `tests/` 下必须**唯一**，否则一个同名的新文件
    会**白拿**豁免（豁免表就变成了「真隐患的藏身处」）。
    """
    by_name: dict[str, list[str]] = {}
    for path in TESTS_DIR.rglob("test_*.py"):
        by_name.setdefault(path.name, []).append(_rel(path))

    ambiguous = []
    for entry in LLM_EXEMPT:
        if "/" in entry:  # 跨目录条目按路径匹配，不受同名影响
            continue
        hits = by_name.get(entry, [])
        if len(hits) > 1:
            ambiguous.append((entry, hits))
    assert not ambiguous, (
        f"豁免表里的文件名在 tests/ 下不唯一 ⇒ 同名文件会白拿豁免: {ambiguous}"
    )


def test_every_exemption_entry_is_justified():
    """⭐ 豁免条目**必须逐条写理由** —— 空理由的豁免等于没有豁免。"""
    empty = [name for name, reason in LLM_EXEMPT.items() if not reason.strip()]
    assert not empty, f"豁免条目没有写理由: {empty}"

"""
================================================================
守卫: 测试期**不得**真连外部依赖 (MCP 子进程 / Milvus / Neo4j / LLM)
================================================================

背景 (2026-10-24 实测, 批次 7-AB):

  `tests/test_permissions_semantics.py` 整跑 **61.65s**, 其中 ~55s 花在
  **拉起 4 个 MCP stdio 子进程**上 —— 每次检索都走第五路(扩展源),
  而第五路会把「已启用的扩展源」逐个真跑一遍(内置 4 个 demo MCP server
  都被 enabled=1 播种进 extensions 表) ⇒ 每个 server 一次 stdio 子进程
  (实测每个 ~2.5s)。同一个文件还连了开发者**正在跑的** Milvus / Neo4j。

  ⚠️ 症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。
  ⇒ 缺的不是"把它改快", 是**闸门**: 任何一条新分支只要碰到检索层,
  就会静默地去真连外部依赖。

本文件钉住的不变量:

  1. ⭐ 权限语义守卫**必须**装 `hermetic(...)` 探针。
     否则: (a) 成本退回 ~62s/轮 —— 它是整轮变异验证里最贵的条目;
           (b) 成本**依赖本机有没有跑着 Milvus/Neo4j** ⇒ 同一份代码在
               开发机与 CI 上量出来的数不是同一个东西。

  2. ⭐ 它**必须**替身第五路的扩展源清单 (`app.api.extensions.list_enabled`)
     —— 否则每次检索都会拉起 4 个 MCP 子进程。

  3. ⭐ 它**必须**用哨兵让 agent 停在检索接缝处
     (`_RetrievalObserved`) —— 否则 agent 会继续往下走, 走进诊断模式 /
     工具循环, 也就是走进外部依赖。

  4. ⭐ 探针**本身**必须真的会记账(自检) —— 否则上面三条都是"装了个摆设"。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 把权限语义守卫里的哨兵删掉        ⇒ 第 4 条的自检用例变红
                                          (诊断分支被触发 ⇒ 探针记账)
  · 把扩展源清单的替身删掉            ⇒ 第 4 条的自检用例变红
                                          (第五路去拉 MCP 子进程)
  · 把探针的记账逻辑去掉(改 _hermetic) ⇒ 第 4 条的自检用例变红
  · 把 `hermetic(...)` 的调用删掉      ⇒ 第 1 条(静态)变红

⚠️ 为什么这些断言写在**另一个文件**里(而不是塞进权限语义守卫自己):
  注册表里有一条变异直接改权限语义守卫 ⇒ 两条断言写在**同一个文件**里
  ⇒ 那条变异会被两条用例同时认领 ⇒ 覆盖矩阵的「唯一性」判据就废了
  (一个变异冒充两件事)。分成两个文件 ⇒ 每条变异在每个被测文件里
  **恰好**一条用例认领。同款: 7-AA 的权重替身守卫。
================================================================
"""

import ast
from pathlib import Path

from tests._hermetic import SEAM_EXTENSION_LIST, ExternalCallBlocked, hermetic

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = BACKEND_ROOT / "tests"

#: 被检查的权限语义守卫文件
PERMISSIONS_GUARD = TESTS_DIR / "test_permissions_semantics.py"

#: 探针模块(必须**独立于**被守护文件 —— 否则变异能顺手把它删掉)
HERMETIC_MODULE = TESTS_DIR / "_hermetic.py"


def _features(path: Path) -> dict[str, bool]:
    """这个测试文件里"该有的构造"是否存在 (纯函数, 只做静态分析)。

    ⚠️ 用 **utf-8-sig** 读: 本仓库有 4 个测试文件带 UTF-8 BOM
    ⇒ 用 "utf-8" 读会把 BOM 当成 U+FEFF 留在正文里 ⇒ ast.parse 直接
    SyntaxError("invalid non-printable character U+FEFF")。
    """
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    out = {
        "uses_hermetic": False,
        "stubs_extension_list": False,
        "raises_sentinel": False,
        "uses_sentinel": False,
    }
    for node in ast.walk(tree):
        # ⚠️ `raise _RetrievalObserved` 是 Raise 节点, 不是 Call ⇒ 必须**先**判它
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name):
            if node.exc.id == "_RetrievalObserved":
                out["raises_sentinel"] = True
            continue
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        # hermetic(...) —— 探针装了没有
        if isinstance(func, ast.Name) and func.id == "hermetic":
            out["uses_hermetic"] = True
            continue
        # no_extensions() —— 第五路的扩展源清单被替身了没有
        #   (替身实现住在 tests/_hermetic.py, 这里只认**调用点*)
        if isinstance(func, ast.Name) and func.id == "no_extensions":
            out["stubs_extension_list"] = True
            continue
        # pytest.raises(_RetrievalObserved) —— 哨兵用上了没有
        if isinstance(func, ast.Attribute) and func.attr == "raises":
            if node.args and isinstance(node.args[0], ast.Name):
                if node.args[0].id == "_RetrievalObserved":
                    out["uses_sentinel"] = True
            continue
        # patch("app.api.extensions.list_enabled", ...) —— 同上的另一种写法
        if isinstance(func, ast.Name) and func.id == "patch" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                if "list_enabled" in first.value:
                    out["stubs_extension_list"] = True
    return out


def test_permissions_test_must_install_the_hermetic_gates():
    """⭐ 权限语义守卫必须把两道**结构性**闸装上: 探针 + 扩展源清单替身。

    ⚠️ 为什么值得单独一个守卫文件(而不是塞进权限语义守卫自己):
      权限语义守卫自己也在被变异(注册表里有变异直接改它),
      两条断言写在**同一个文件**里 ⇒ 那条变异会被两条用例同时认领
      ⇒ 覆盖矩阵的「唯一性」判据就废了。
    """
    assert PERMISSIONS_GUARD.is_file(), f"缺少 {PERMISSIONS_GUARD}"
    assert HERMETIC_MODULE.is_file(), (
        f"缺少 {HERMETIC_MODULE} —— 探针必须住在**独立模块**里: "
        "探针与被守护对象同生共死的话, 变异顺手删掉它就变成 no-op(打偏)"
    )

    feats = _features(PERMISSIONS_GUARD)

    missing = []
    if not feats["uses_hermetic"]:
        missing.append("hermetic(...) 探针")
    if not feats["stubs_extension_list"]:
        missing.append("no_extensions() 扩展源清单替身(第五路不许拉 MCP 子进程)")

    assert not missing, (
        "权限语义守卫没有装齐闸门: " + ", ".join(missing) + "\n"
        "  实测(2026-10-24): 该文件整跑 61.65s, 其中 ~55s 花在拉起 4 个 MCP\n"
        "  stdio 子进程上(第五路逐个真跑已启用的扩展源, 每个 ~2.5s),\n"
        "  还顺手连了开发者正在跑的 Milvus / Neo4j 容器。\n"
        "  症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。\n"
        "  修法: 探针(hermetic) + 扩展源清单替身 + 哨兵(停在检索接缝处)"
    )


def test_permissions_test_must_stop_at_the_retrieval_seam():
    """⭐ 权限语义守卫必须用哨兵让 agent **停在检索接缝处**。

    ⭐ 为什么这条独立成一条用例(而不是并进上面那条):
      覆盖矩阵的判据是「一条变异 ↔ 一条用例」。上面那条守"闸门装没装",
      这条守"哨兵用没用" ⇒ 两类变异各认领一条, 不互相冒充。

    ⭐ 为什么哨兵是必需的:
      假检索若返回一个结果字典, agent 会**继续往下走** ——
      troubleshoot 的 `is_high_risk=True` 分支 = 「KB 未命中」= **诊断模式**
      ⇒ 会真跑 DiagnosticAgent → 真检索(真 Milvus/Neo4j/MCP) + 真 LLM;
      员工节点会进工具循环 → 真检索。
      ⇒ 「往下走」就是「走进外部依赖」。
    """
    assert PERMISSIONS_GUARD.is_file(), f"缺少 {PERMISSIONS_GUARD}"

    feats = _features(PERMISSIONS_GUARD)

    missing = []
    if not feats["uses_sentinel"]:
        missing.append("pytest.raises(_RetrievalObserved)")
    if not feats["raises_sentinel"]:
        missing.append("raise _RetrievalObserved(假检索抓到参数就抛异常)")

    assert not missing, (
        "权限语义守卫没有用哨兵让 agent 停在检索接缝处: " + ", ".join(missing) + "\n"
        "  少了它, 假检索返回结果字典 ⇒ agent 继续往下走 ⇒\n"
        "  troubleshoot 进诊断模式(真检索 + 真 LLM)、员工节点进工具循环(真检索)\n"
        "  ⇒ 同一个文件又去碰外部依赖, 而症状只是「它变慢了」。"
    )


def test_the_tripwire_actually_records_an_external_call():
    """⭐ 探针**自己**必须真的会记账 —— 否则上面那条守卫钉的是"装了个摆设"。

    ⭐ 为什么用"记账"而不是"抛异常"来判:
      产品里的降级路径大量 `except Exception: return None`
      ⇒ 探针抛的异常会被安静地吃掉 ⇒ 只看"有没有抛"会漏判。
      探针先记账再抛 ⇒ 吞掉也不掉。

    ⚠️ 这条用例必须能**变红**:
      把 `tests/_hermetic.py` 里的记账去掉(或让接缝表指错目标) ⇒ 本用例红。
    """
    with hermetic("self-check", seams=(SEAM_EXTENSION_LIST,)) as report:
        assert SEAM_EXTENSION_LIST in report.installed, (
            f"接缝 {SEAM_EXTENSION_LIST} 没装上(跳过: {report.skipped}) —— "
            "依赖缺失会让探针静默失效"
        )
        try:
            from app.api.extensions import list_enabled

            list_enabled()
        except ExternalCallBlocked:
            pass
        except Exception:  # pragma: no cover - 接缝没拦住时的兜底
            pass

    assert report.attempts, (
        "探针一次都没记账 —— 它是摆设。\n"
        "  这意味着「测试期不得真连外部依赖」这条守卫**根本没有生效**:\n"
        "  权限语义守卫会悄悄去拉 MCP 子进程 / 连 Milvus / 连真 LLM,\n"
        "  而症状只是「这个文件变慢了」—— 不报错、不告警、测试照样全绿。"
    )

"""
================================================================
守卫: 测试期**不得**真连外部依赖 (Milvus / BM25 / 重排模型 / MCP 子进程)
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

⭐ 切片 1 的架构变化（2026-12-06）—— 这条守卫跟着换了一副面孔:

  旧架构: 权限语义守卫靠「哨兵」停在检索接缝处（`_RetrievalObserved`），
          外加 `hermetic(...)` 探针 + 扩展源清单替身。
  新架构: 检索只有**一个**入口 —— `app/agent/kernel/knowledge.py::search_documents`，
          它下面才是三条存储后端（向量库 / BM25 / 重排模型）。
          ⇒ 隔离点从"哨兵"搬到了**存储后端**：
             把这三条后端 patch 掉，就不可能碰到真 Milvus / 真索引 / 真模型。
          ⇒ 而**扩展源检索路已随切片 1 下线**（第五路没了），
             "扩展源清单替身"这条要求**没有对象了** ⇒ 改成
             "不许再引用已下线的扩展源接口"（否则就是死引用）。

本文件钉住的不变量:

  1. ⭐ 权限语义守卫**必须**把三条存储后端都 patch 掉
     （`vector_store.get_vector_store` / `bm25.get_bm25` / `reranker.rerank`）
     —— 否则: (a) 成本退回 ~62s/轮 —— 它是整轮变异验证里最贵的条目;
           (b) 成本**依赖本机有没有跑着 Milvus/Neo4j** ⇒ 同一份代码在
               开发机与 CI 上量出来的数不是同一个东西。

  2. ⭐ 权限语义守卫**不得**再引用已下线的扩展源检索接口
     —— 第五路随切片 1 消失，留着引用只会让人以为还有第五路。

  3. ⭐ 探针**本身**必须真的会记账(自检) —— 否则上面两条都是"装了个摆设"。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 把存储后端的 patch 删掉          ⇒ 第 1 条(静态)变红
  · 让守卫重新引用扩展源清单          ⇒ 第 2 条(静态)变红
  · 把 `tests/_hermetic.py` 里的记账去掉 ⇒ 第 3 条变红

⚠️ 为什么这些断言写在**另一个文件**里(而不是塞进权限语义守卫自己):
  注册表里有一条变异直接改权限语义守卫 ⇒ 两条断言写在**同一个文件**里
  ⇒ 那条变异会被两条用例同时认领 ⇒ 覆盖矩阵的「唯一性」判据就废了
  (一个变异冒充两件事)。分成两个文件 ⇒ 每条变异在每个被测文件里
  **恰好**一条用例认领。同款: 7-AA 的权重替身守卫。
================================================================
"""

import ast
from pathlib import Path

from tests._hermetic import SEAM_PACK_SERVER_LIST, ExternalCallBlocked, hermetic

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = BACKEND_ROOT / "tests"

#: 被检查的权限语义守卫文件
PERMISSIONS_GUARD = TESTS_DIR / "test_permissions_semantics.py"

#: 探针模块(必须**独立于**被守护文件 —— 否则变异能顺手把它删掉)
HERMETIC_MODULE = TESTS_DIR / "_hermetic.py"

#: ⭐ 切片 1 之后, 检索底下的三条**存储后端**（真连外部的口子）。
#:   向量库 / BM25 索引 / 重排模型 —— 权限语义守卫必须逐条 patch。
STORAGE_SEAMS = (
    # ⭐ 切片 5.5：向量库端口由旧的 Milvus 封装换成 vector_store（pgvector）
    #   ⇒ 接缝名跟着实现走，否则这条守卫钉的是一个已不存在的目标
    #   （永远"缺 patch" ⇒ 恒红，或被改成通配后恒绿）。
    "app.knowledge.retrieval.vector_store.get_vector_store",
    "app.knowledge.retrieval.bm25.get_bm25",
    "app.knowledge.retrieval.reranker.rerank",
)

#: ⭐ 已随切片 1 下线的扩展源检索接口（第五路）。
#:   权限语义守卫**不得**再引用它们 —— 引用即死代码，也说明有人以为第五路还在。
RETIRED_EXTENSION_APIS = (
    "app.modules.extensions.router.list_enabled",
    "no_extensions",
)


def _read(path: Path) -> str:
    """⚠️ 用 **utf-8-sig** 读: 本仓库有 4 个测试文件带 UTF-8 BOM
    ⇒ 用 "utf-8" 读会把 BOM 当成 U+FEFF 留在正文里 ⇒ ast.parse 直接
    SyntaxError("invalid non-printable character U+FEFF")。
    """
    return path.read_text(encoding="utf-8-sig")


def _patched_targets(path: Path) -> set[str]:
    """这个测试文件里 `patch("...")` 覆盖了哪些目标（全名）。

    ⭐ 判据是**字符串字面量** —— 因为 patch 的第一个参数就是目标全名，
    源码里一眼能看见，比追调用图可靠。
    """
    tree = ast.parse(_read(path))
    out: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "patch") or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            out.add(first.value)
    return out


def test_permissions_test_must_stub_the_storage_backends():
    """⭐ 权限语义守卫必须把**三条存储后端**都 patch 掉。

    ⚠️ 为什么值得单独一个守卫文件(而不是塞进权限语义守卫自己):
      权限语义守卫自己也在被变异(注册表里有变异直接改它),
      两条断言写在**同一个文件**里 ⇒ 那条变异会被两条用例同时认领
      ⇒ 覆盖矩阵的「唯一性」判据就废了。

    ⚠️ 为什么判据落在**存储后端**而不是"检索接缝"（切片 1 之前）:
      新架构里检索只有一个入口（`app/agent/kernel/knowledge.py::search_documents`），
      而权限语义守卫**要真的跑它**（它验的就是检索层怎么用范围）⇒
      哨兵式的"停在接缝处"不再适用 ⇒ 隔离点下移到三条存储后端。
    """
    assert PERMISSIONS_GUARD.is_file(), f"缺少 {PERMISSIONS_GUARD}"
    assert HERMETIC_MODULE.is_file(), (
        f"缺少 {HERMETIC_MODULE} —— 探针必须住在**独立模块**里: "
        "探针与被守护对象同生共死的话, 变异顺手删掉它就变成 no-op(打偏)"
    )

    targets = _patched_targets(PERMISSIONS_GUARD)
    missing = [seam for seam in STORAGE_SEAMS if seam not in targets]

    assert not missing, (
        "权限语义守卫没有 patch 掉这些存储后端: " + ", ".join(missing) + "\n"
        "  实测(2026-10-24): 该文件整跑 61.65s, 其中 ~55s 花在拉起 4 个 MCP\n"
        "  stdio 子进程上, 还顺手连了开发者正在跑的 Milvus / Neo4j 容器。\n"
        "  症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。\n"
        f"  修法: 给这些目标各加一个 patch —— {', '.join(STORAGE_SEAMS)}"
    )


def test_permissions_test_must_not_reach_the_retired_extension_path():
    """⭐ 权限语义守卫**不得**再引用已下线的扩展源检索接口。

    第五路（扩展源检索）随切片 1 一起下线 ⇒
    `app.modules.extensions.router.list_enabled` / `no_extensions()` 在检索路径上
    **没有对象了** ⇒ 留着引用只会让人以为第五路还在。

    ⚠️ 为什么独立成一条用例(而不是并进上面那条):
      覆盖矩阵的判据是「一条变异 ↔ 一条用例」。上面那条守"存储后端 patch 没装",
      这条守"死引用清没清" ⇒ 两类变异各认领一条, 不互相冒充。
    """
    assert PERMISSIONS_GUARD.is_file(), f"缺少 {PERMISSIONS_GUARD}"

    src = _read(PERMISSIONS_GUARD)
    offenders = [name for name in RETIRED_EXTENSION_APIS if name in src]

    assert not offenders, (
        f"权限语义守卫还在引用已下线的扩展源检索接口 {offenders} —— "
        "第五路随切片 1 下线了, 这些引用只可能是死代码"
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
    with hermetic("self-check", seams=(SEAM_PACK_SERVER_LIST,)) as report:
        assert SEAM_PACK_SERVER_LIST in report.installed, (
            f"接缝 {SEAM_PACK_SERVER_LIST} 没装上(跳过: {report.skipped}) —— "
            "依赖缺失会让探针静默失效"
        )
        try:
            # ⭐ 切片 2 (2d): 「扩展源清单」的真身是**领域包**
            #   (`app.agent.tools.toolbinding.server_configs`), 不再是 extensions 表。
            # ⚠️ S4 目录重组后模块在 `app.agent.tools` ⇒ 旧路径 `app.packs.toolbinding`
            #   已不存在（ImportError 会被下面 except 吞掉 ⇒ 探针记账为空 ⇒ 假红）。
            from app.agent.tools import toolbinding

            toolbinding.server_configs(None)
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

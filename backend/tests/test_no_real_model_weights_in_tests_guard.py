"""
================================================================
守卫: 测试期**不得**真读模型权重 (~1.2GB 重排 / ~2GB 嵌入)
================================================================

背景 (2026-10-24 实测, 批次 7-AA):

  `tests/test_model_preload_gate_guard.py` 有 4 条用例调 `warmup_models()`,
  而 `warmup_models()` 里有一句 `rerank("预热查询", ["预热文档"], top_n=1)` ——
  它会走 request_reranker() -> _get_reranker() -> _load_reranker()
  ⇒ **真去读 ~1.2GB 权重**。

  实测: 该文件整跑 65.5s, 其中 **53s(81%)** 花在这 4 次真加载上
  (首次 27s, 之后走 OS 页缓存 11s / 7.5s / 7.2s)。
  而该文件**一条断言都不依赖重排权重** ⇒ 纯浪费。

  ⚠️ 更阴的后果: **成本模型依赖本机有没有权重**。
    同一份代码, 装了权重的开发机跑 65.5s, CI(没下模型)跑 ~12s
    ⇒ 差 5 倍, 预算按哪台机器的数算都会对不上另一台。

本文件钉住的不变量:

  1. ⭐ 加载闸门守卫**必须**把重排加载器替身掉。
     否则: (a) 成本退回 65s/轮 —— 228 轮里这个文件一家占 19.6% 机时;
           (b) 成本变得**依赖本机是否装了权重** ⇒ 预算模型对不上 CI。

  2. ⭐ 替身必须**真的被走到** —— 这条由加载闸门守卫自己那条守恒律用例
     (`test_warmup_attempts_reranker_load_without_reading_weights`) 钉。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 把加载闸门守卫里的替身删掉 ⇒ test_preload_gate_must_stub_the_reranker_loader 变红
  · 把预热里的重排加载删掉 ⇒ 加载闸门守卫的守恒律用例变红(见该文件)
"""

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = BACKEND_ROOT / "tests"

#: 被检查的加载闸门守卫文件
PRELOAD_GUARD = TESTS_DIR / "test_model_preload_gate_guard.py"

#: 必须被替身的加载器 (属性名)
LOADER_ATTRS = {"_load_reranker", "_load_embedder"}


def _stubbed_attrs(path: Path) -> set[str]:
    """这个文件里**被替身**掉的加载器属性名 (纯函数, 只做静态分析)。

    认得的替身形态 (都是本仓库真实用到的):
      · monkeypatch.setattr(ec, "_load_reranker", ...)   —— 属性名是第 2 个位置参数
      · patch.object(ec, "_load_reranker", ...)        —— 同上
      · patch("..._load_reranker", ...)                —— 字符串形态

    ⚠️ 只认**位置参数**里的字面量属性名 —— 不做字符串模糊匹配:
      注释里提到 "_load_reranker" 是这个守卫文件里的常态(自指 + 原因说明),
      粗匹配会把注释当成配置(同款坑: conftest 里 MODEL_LOAD_ON_REQUEST 的教训)。

    ⚠️ 用 **utf-8-sig** 读: 本仓库有 4 个测试文件带 UTF-8 BOM
      (test_ingestion_ingest.py / test_isolation_guard.py /
       actions/test_action_sink.py / learn_l5/test_l5_03_score_composite.py)
      ⇒ 用 "utf-8" 读会把 BOM 当成 U+FEFF 留在正文里 ⇒ ast.parse 直接
      SyntaxError("invalid non-printable character U+FEFF")。
      utf-8-sig 对「有 BOM / 没 BOM」两种文件都能读。
    """
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        # patch("...._load_reranker", ...) / patch.object(mod, "_load_reranker", ...)
        if isinstance(func, ast.Name) and func.id == "patch" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                for attr in LOADER_ATTRS:
                    if attr in first.value:
                        found.add(attr)
            continue
        if isinstance(func, ast.Attribute) and func.attr == "object":
            if len(node.args) >= 2:
                second = node.args[1]
                if isinstance(second, ast.Constant) and second.value in LOADER_ATTRS:
                    found.add(second.value)
            continue
        # monkeypatch.setattr(ec, "_load_reranker", ...)
        if isinstance(func, ast.Attribute) and func.attr == "setattr":
            if len(node.args) >= 2:
                second = node.args[1]
                if isinstance(second, ast.Constant) and second.value in LOADER_ATTRS:
                    found.add(second.value)
    return found


def test_preload_gate_must_stub_the_reranker_loader():
    """⭐ 加载闸门守卫**必须**把重排加载器替身掉。

    ⚠️ 为什么这条值得单独一个守卫文件(而不是塞进加载闸门守卫自己):
      加载闸门守卫自己也在被变异(注册表里有一条变异直接改它的替身那行),
      两条断言写在**同一个文件**里 ⇒ 那条变异会被两条用例同时认领
      ⇒ 覆盖矩阵的「唯一性」判据就废了(一个变异被两条用例认领)。
      分成两个文件 ⇒ 每条变异在每个被测文件里**恰好**一条用例认领。
    """
    assert PRELOAD_GUARD.is_file(), f"缺少 {PRELOAD_GUARD}"

    stubbed = _stubbed_attrs(PRELOAD_GUARD)

    assert "_load_reranker" in stubbed, (
        "加载闸门守卫没有替身掉 _load_reranker —— "
        "warmup_models() 里的 rerank() 会真去读 ~1.2GB 权重\n"
        "  实测(2026-10-24): 该文件整跑 65.5s, 其中 53s(81%) 花在这 4 次真加载上\n"
        "  ⇒ 228 轮变异验证里, 这个文件一家吃掉 19.6% 机时\n"
        "  ⇒ 而且成本变得依赖本机有没有装权重(CI 上没模型 ⇒ 同一个文件只要 ~12s)\n"
        "  修法: 用替身接住 _load_reranker(加载路径本身照走, 只替身读权重那一步)"
    )


def test_stubbing_the_loader_must_not_silence_the_real_calls():
    """⭐ 替身**不得**把「真加载器被直接调用」这件事藏起来。

    ⚠️ 为什么单独查「直接调用」:
      替身是给**加载路径**用的; 如果某个文件绕过替身、直接调
      `ec._load_reranker()`, 那就是**真读权重** ⇒ 成本又回来了,
      而静态扫「有没有替身」是**看不出来**的(两个形态可以同时存在)。

    ⇒ 这一条把「有替身」和「没有绕过替身」两件事分开钉。

    变红方式: 在加载闸门守卫里加一句 `ec._load_reranker()` 直接调用。
    """
    direct: dict[str, list[str]] = {}
    for path in sorted(TESTS_DIR.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        names: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in LOADER_ATTRS:
                names.add(func.attr)
        if names:
            direct[path.name] = sorted(names)

    # ⭐ 登记清单: 允许**直接调用**真加载器的文件, 以及它凭什么安全。
    #   键 = 文件名, 值 = (直接调用了谁, 为什么不会真读权重)
    allowed: dict[str, tuple[tuple[str, ...], str]] = {
        "test_model_local_load_guard.py": (
            ("_load_embedder", "_load_reranker"),
            "模型库本身被 fake_model_libs 替身了"
            "(sys.modules 里注入假 sentence_transformers + FlagEmbedding 置 None)"
            " ⇒ 加载器跑到的是假库, 不读任何权重",
        ),
    }

    violations: list[str] = []
    for name, attrs in sorted(direct.items()):
        entry = allowed.get(name)
        if entry is None:
            violations.append(f"{name}: 直接调用了 {attrs}, 但**没有登记**")
            continue
        allowed_attrs, reason = entry
        missing = [a for a in attrs if a not in allowed_attrs]
        if missing:
            violations.append(f"{name}: 直接调用了未授权的 {missing}")
        # 登记的前提还在不在? (替身被删 ⇒ 登记失效 ⇒ 必须报出来)
        if "fake_model_libs" not in (TESTS_DIR / name).read_text(encoding="utf-8-sig"):
            violations.append(
                f"{name}: 登记理由不再成立 —— fake_model_libs 替身不见了 ⇒ 现在会真读权重({reason})"
            )

    assert not violations, "测试期真读模型权重(成本 + 机器相关性都会失控):\n  " + "\n  ".join(
        violations
    )

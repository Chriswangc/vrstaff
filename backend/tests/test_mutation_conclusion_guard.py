r"""
================================================================
守卫: 变异验证脚本的**结论段**必须诚实（2026-10-23，批次 7 收尾）
================================================================
背景（本轮真踩出来的三处）:

  ① 结论段那句「全部守卫都**证明了自己能红**」在**有跳过**时是**谎报**
     ⇒ 本地读者拿到一个假绿（CI 侧后来加了 skip-gate 已堵住 CI，
       但本地跑脚本的人看到的仍是"全部"）。

  ② 三种跳过里，**「目标文件不存在」这一种只打印不计数** ⇒ 它不进分母
     ⇒ 结论照样照抄"全部" ⇒ 仍然谎报。

  ③ CI 闸门是 `grep -E '^\[verify\] ℹ️ .*跳过'` ⇒ 命中就把 job 弄红。
     而冗余断言分析项 / 部分覆盖**性质其实已被验证**（只是覆盖面少了一部分）
     ⇒ 那几行**不该**含"跳过"二字 —— 否则语义与机械效果自相矛盾
     （行内写着"不影响结论"却真的让 job 变红）。

本守卫守的契约（结论段住在纯函数 `_render_conclusion()` 里，可直接调）:
  · 0 跳过 + 0 部分覆盖 ⇒ 第一行**逐字**是历史那句（文档/CHANGELOG 引用的就是它）
  · 有跳过 ⇒ 不再说"全部"，改说「已验证的 N 条」+ ⚠️「"全部"不成立」
  · 「已验证 N 条」+「另有 M 条被跳过」== 行为变异总条数（**互补**，不多不少）
  · 冗余断言分析项 / 部分覆盖 **不进分母**（否则"已验证 N 条"会少报）
  · 闸门命中表: 只有**行为作用域**的行命中；冗余/部分覆盖**一行都不命中**
================================================================
"""

import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND_ROOT))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

REPO_ROOT = _BACKEND_ROOT.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"

#: 历史文档与 CHANGELOG 引用的那句 —— **逐字**（改动它 ⇒ 文档与实跑对不上）
ALL_GREEN_LINE = (
    "[verify] ✅ 全部守卫都**证明了自己能红** —— "
    "把被它们守的行为破坏掉, 它们确实会红, 不是永远绿的摆设"
)


def _gate_pattern() -> re.Pattern[str]:
    """从**已提交的 ci.yml** 里抽闸门模式（不手抄）。

    ⚠️ 纪律: 喂进去的必须是"生产里真正被匹配的那一串" ⇒ 模式从 ci.yml 抽，
    待判定文本 = **本函数真实渲染出来的行**（不是手写样本）。
    ⭐ ci.yml 里模式**只允许有一个定义**（`PATTERN=` 或 `grep -X '...'`）——
    两处各写一份的模式会**各自漂移** ⇒ 闸门的实际行为与人的理解不一致
    （同一件事两份表述的老坑）。
    """
    src = CI_YML.read_text(encoding="utf-8")
    found = set(re.findall(r"grep -[a-zA-Z]* '([^']*跳过[^']*)'", src))
    found |= set(re.findall(r"PATTERN='([^']*跳过[^']*)'", src))
    assert len(found) == 1, (
        f"ci.yml 里的闸门模式有 {len(found)} 种写法 ⇒ 它们可能已经漂移: {found}"
    )
    return re.compile(found.pop())


def _render(
    *,
    ok: bool = True,
    total_behavior: int = 128,
    anchor_skipped: list[str] | None = None,
    tests_skipped: list[str] | None = None,
    target_missing_skipped: list[str] | None = None,
    partial_coverage: list[tuple[str, list[str]]] | None = None,
    test_anchor_skipped: list[str] | None = None,
    test_tests_skipped: list[str] | None = None,
) -> list[str]:
    return vm._render_conclusion(
        ok=ok,
        total_behavior=total_behavior,
        anchor_skipped=anchor_skipped or [],
        tests_skipped=tests_skipped or [],
        target_missing_skipped=target_missing_skipped or [],
        partial_coverage=partial_coverage or [],
        test_anchor_skipped=test_anchor_skipped or [],
        test_tests_skipped=test_tests_skipped or [],
    )


# ── ① 0 跳过 + 0 部分覆盖: 第一行逐字不变 ──────────────────────────────
def test_zero_skip_keeps_the_canonical_sentence_verbatim():
    lines = _render()
    assert lines[0] == ALL_GREEN_LINE, (
        "0 跳过时第一行必须**逐字**是历史那句 —— 文档与 CHANGELOG 引用的就是它"
    )
    assert not any('全部"不成立' in line for line in lines)
    assert not any("只跑了部分用例" in line for line in lines)


# ── ② 有跳过: 不再说"全部" ──────────────────────────────────────────────
def test_skipped_entries_invalidate_the_word_all():
    lines = _render(anchor_skipped=["锚点不适用的那条"])
    joined = "\n".join(lines)
    assert "全部守卫都**证明了自己能红**" not in joined, (
        "有跳过时**绝不能**再说'全部守卫都证明了自己能红'"
    )
    assert "已验证的 127 条守卫都**证明了自己能红**" in joined
    assert '"全部"不成立' in joined
    assert "另有 1 条被跳过" in joined


def test_all_three_skip_kinds_are_counted():
    """三种跳过**必须全进分母** —— 漏掉任何一种 ⇒ "全部"就在为没验证的性质背书。"""
    for kwargs in (
        {"anchor_skipped": ["A"]},
        {"tests_skipped": ["B"]},
        {"target_missing_skipped": ["C"]},
    ):
        lines = _render(**kwargs)
        joined = "\n".join(lines)
        assert "全部守卫都**证明了自己能红**" not in joined, (
            f"{list(kwargs)[0]} 这种跳过没有被计入分母 ⇒ 结论仍在谎报"
        )
        assert "已验证的 127 条守卫都**证明了自己能红**" in joined
        assert "另有 1 条被跳过" in joined


# ── ③ 口径: N + M == 行为变异总数（互补，不多不少）──────────────────────
def test_verified_plus_skipped_equals_total():
    total = 128
    lines = _render(
        total_behavior=total,
        anchor_skipped=["A"],
        tests_skipped=["B"],
        target_missing_skipped=["C"],
    )
    joined = "\n".join(lines)
    assert "已验证的 125 条守卫都**证明了自己能红**" in joined, (
        "已验证 N + 跳过 M 必须等于行为变异总条数（128 - 3 = 125）"
    )
    assert "另有 3 条被跳过" in joined


# ── ④ 冗余断言分析项 / 部分覆盖 **不进分母** ────────────────────────────
def test_redundancy_analysis_does_not_shrink_the_verified_count():
    """冗余项是"附加分析"，主性质**已验证** ⇒ 不该让"已验证 N 条"变少。

    ⚠️ 必须**同时**给一条行为跳过 —— 否则 0 跳过会走「全部」那一支，
    根本不会出现"已验证 N 条"（实测踩过：断言写错 ⇒ 守卫自己红了）。
    """
    lines = _render(
        total_behavior=128,
        anchor_skipped=["A"],
        test_anchor_skipped=["冗余A"],
        test_tests_skipped=["冗余B"],
    )
    joined = "\n".join(lines)
    assert "已验证的 127 条守卫都**证明了自己能红**" in joined, (
        "冗余分析项被跳过了还把'已验证 N 条'算少 ⇒ 少报"
        "（127 = 128 - 1 条行为跳过，冗余项**不进分母**）"
    )
    assert "已验证的 125 条" not in joined, "冗余项混进了分母 ⇒ 少报"
    assert "另有 2 条**冗余断言分析**项**本轮未做**" in joined


def test_partial_coverage_is_counted_as_verified_but_called_out():
    """部分覆盖: 该变异**确实变红了** ⇒ 计入已验证；但覆盖面少 ⇒ 必须点名。"""
    lines = _render(
        total_behavior=128,
        anchor_skipped=["A"],
        partial_coverage=[("办公室四态守卫", ["tests/test_office_endpoint.py"])],
    )
    joined = "\n".join(lines)
    assert "已验证的 127 条守卫都**证明了自己能红**" in joined
    assert "**其中** 1 条变异**只跑了部分用例**" in joined
    assert "下列 1 条变异**只跑了部分用例**" in joined


# ── ⑤ 有守卫仍绿 ────────────────────────────────────────────────────────
def test_still_green_branch():
    lines = _render(ok=False)
    assert lines[0] == "[verify] ⚠️ 有守卫在变异产品行为后仍绿 —— 它**根本没在守**对应性质"
    assert "全部守卫都" not in "\n".join(lines)


# ── ⑥ 闸门命中表: 只有行为作用域的行命中 ────────────────────────────────
def test_gate_only_hits_behavior_scope_lines():
    """CI 闸门 = `grep -E '^\\[verify\\] ℹ️ .*跳过'` ⇒ 命中就 job 红。

    ⇒ 只有"行为变异整条没跑"才该红；冗余分析项 / 部分覆盖**不该红**。
    """
    rx = _gate_pattern()

    # 支①: 0 跳过 ⇒ 一行都不该命中
    assert [line for line in _render() if rx.search(line)] == []

    # 支②: 有跳过 ⇒ **要**命中（性质没被验证 ⇒ job 该红）
    hits = [line for line in _render(anchor_skipped=["A"]) if rx.search(line)]
    assert hits, "有行为变异被跳过时闸门必须命中 —— 否则 CI 会绿着一个盲区"
    assert all("冗余" not in hit and "只跑了部分用例" not in hit for hit in hits), (
        f"命中行里混进了不该红的: {hits}"
    )

    # 支③: 只有部分覆盖 ⇒ 一行都不该命中（性质已被验证，只是覆盖面少）
    hits = [
        line
        for line in _render(partial_coverage=[("M", ["tests/x.py"])])
        if rx.search(line)
    ]
    assert hits == [], f"部分覆盖不该让 job 变红，却命中了: {hits}"

    # 支④: 只有冗余分析项没做 ⇒ 一行都不该命中
    hits = [
        line
        for line in _render(test_anchor_skipped=["R"], test_tests_skipped=["R2"])
        if rx.search(line)
    ]
    assert hits == [], f"冗余分析项没做不该让 job 变红，却命中了: {hits}"


# ── ⑦ 明细清单: 三种跳过**分别**点名 ────────────────────────────────────
def test_each_skip_kind_is_named_separately():
    lines = _render(
        anchor_skipped=["A"], tests_skipped=["B"], target_missing_skipped=["C"]
    )
    joined = "\n".join(lines)
    assert "因锚点不适用被跳过" in joined
    assert "因用例文件在本 checkout 不存在被跳过" in joined
    assert "因目标文件在本 checkout 不存在被跳过" in joined
    assert "· A" in joined and "· B" in joined and "· C" in joined


# ── ⑧ 纯函数性: 同样的输入 ⇒ 同样的输出；不改调用方的列表 ──────────────
def test_render_is_pure():
    anchor = ["A"]
    partial = [("M", ["tests/x.py"])]
    first = _render(anchor_skipped=anchor, partial_coverage=partial)
    second = _render(anchor_skipped=anchor, partial_coverage=partial)
    assert first == second, "同一输入必须给出同一输出（纯函数）"
    assert anchor == ["A"], "渲染不得改动调用方传进来的列表"
    assert partial == [("M", ["tests/x.py"])], "渲染不得改动调用方传进来的列表"


# ══════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════
# ⑨ ⭐ 把「闸门命中 N 行」这个**数字**变成**可执行**的断言
# ══════════════════════════════════════════════════════════════════════
# 动机（办公室会话 2026-10-23 提的 ⑥）：ci.yml 注释里写着"命中 8 行、全部行为作用域"
#   —— 这个数字和"每条 1.42 分钟"是**同一个坑的形状**：**注释里的数字会自我强化**
#   （下一个人拿它当依据，而它没人验过）。
#
# ⭐⭐ 判据必须用**闸门模式自己的定义域**（办公室会话 2026-10-23 的同款教训：
#   我第一版写成"每条含'跳过'的行都该被命中"，把结论那句 **⚠️** 前缀的行也算进去了
#   ⇒ 守卫自己红了。**结论那句 ⚠️ 本来就该在判定域外** ——
#   枚举由 ℹ️ 前缀的明细行负责，结论只负责说"全部"不成立）。
#   ⇒ 判定域 = 闸门模式自己说的：`[verify] ℹ️ ` 开头 **且** 含"跳过"。
#
# ⇒ 这里把五件事变成断言:
#   ① 提到"跳过"的行，要么**被闸门命中**，要么**前缀就不是** `[verify] ℹ️ `
#      （明确在判定域外）⇒ 不允许"说了跳过、却悄悄逃出闸门"（= CI 绿着盲区）。
#      ⭐ 这条**不是同义反复**: 若有人把 ci.yml 的模式改窄（如只认 `跳过(`），
#      明细行会掉出判定域 ⇒ **本条先红**。
#   ② **冗余断言分析**的行**一律不许**含"跳过"二字（否则误红 job）。
#   ③ 行为作用域里、**在判定域内**的行**必须**含"跳过" ⇒
#      有人把某个行为跳过行的"跳过"去掉 ⇒ 闸门瞎了 ⇒ **本条先红**。
#   ④ 闸门命中的行集合 **==** 行为作用域的跳过行集合，且条数 > 0
#      ⇒ ci.yml 注释里那个"N 行"**由代码算出来**（并在 CI 日志里打印）。
#   ⑤ 闸门命中的行里**不许**出现"冗余"/"只跑了部分用例" ⇒ **按文本**判的独立路径
#      （与 ④ 的**按结构**判交叉印证: 同一件事两份表述，各自漂移时至少有一条还在）。
#      这两类**性质已验证**（只是覆盖面少了一部分）⇒ 不该让 job 变红。
#
# ⚠️ 口径纪律 ①: 必须**同时**扫 `print(...)` / `lines.append(...)` / `lines.extend(...)`
#   —— 结论段抽成纯函数后那些行从 print 变成了 append；
#   只扫 print 会**漏报**（实测漏 3 行，而工具自己还报「✅ 无漏抓」）。
# ⚠️ 口径纪律 ②: 作用域判定用**结构证据** = 该行**引用到的变量名**（AST Name 集合）
#   + 所在循环的迭代对象；**不用措辞**（按措辞分类必然出错：同一段文案会在不同作用域出现）。
#   ⭐ 为什么用"引用到的名字"而不是"渲染出来的文本"做判定：
#   渲染会把**实参抹掉**（`", ".join(_missing_behavior_targets)` → `{', '.join(...)}`）
#   ⇒ 名字没了 ⇒ 按文本子串分类会**把预检行判成 OTHER** ⇒ 计数少 1 行（8 vs 7）。
#   （这是我第一版的真错：加了 `_missing_behavior_targets` 到变量表也没用 —— 文本里根本没有它。）
#   ⭐ 名字集合是**精确匹配** ⇒ 不再有"test_anchor_skipped 里含 anchor_skipped 子串"那个顺序坑。


@dataclass(frozen=True)
class _OutputLine:
    """脚本里一行会打印给用户看的输出。"""

    scope: str  # 循环归属: BEHAVIOR / TEST / MODULE
    kind: str  # print / append / extend
    text: str  # 渲染后的行（f-string 插值换成占位）
    names: frozenset[str]  # 该行**引用到的变量名**（结构证据，不是措辞）


def _render_expr(node: ast.AST) -> str:
    """把一个表达式渲染成**运行时同形**的字符串（f-string 插值换成占位）。"""
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                expr = (
                    ast.unparse(value.value)
                    if isinstance(value, ast.FormattedValue)
                    else "X"
                )
                parts.append("{" + expr + "}")
        return "".join(parts)
    if isinstance(node, ast.BinOp):
        return _render_expr(node.left) + _render_expr(node.right)
    if isinstance(node, ast.Name):
        return "{" + node.id + "}"
    if isinstance(node, ast.Call):
        return "{" + ast.unparse(node.func) + "(...)}"
    if isinstance(node, ast.List):
        return "[" + ", ".join(_render_expr(e) for e in node.elts) + "]"
    return "{" + ast.unparse(node) + "}"


def _render_all(node: ast.AST) -> list[str]:
    """一个调用参数可能渲染出**多行**（`extend` 的生成器 / 列表字面量）。"""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        out: list[str] = []
        for elt in node.elts:
            out.extend(_render_all(elt))
        return out
    if isinstance(node, ast.GeneratorExp):
        return _render_all(node.elt)
    return [_render_expr(node)]


def _scan_output() -> tuple[list[_OutputLine], int]:
    """抽出变异脚本里**所有会打印给用户看的行**，并标出它属于哪个作用域。

    返回 (行列表, **输出调用总数**)。

    ⚠️ 必须**同时**扫 `print` / `append` / `extend` 三种形态 ——
    只扫 print 会漏报（实测漏 3 行，而工具自己还报「✅ 无漏抓」）。

    ⭐ 第二个返回值是**口径自证**：光说"命中 N 行"会让人问"你一共看了多少个东西" ——
    而"调用数"与"[verify] 行数"是**两个不同的数**（实参不是字符串字面量的调用
    如 `print(out[-300:])` / `lines.append(name)` **算调用、不算行**）
    ⇒ 以前者为准、后者为准，必须**当场算出来**，不能靠猜。
    """
    path = Path(vm.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out: list[_OutputLine] = []
    total_calls = 0

    def walk(node: ast.AST, scope: str) -> None:
        nonlocal total_calls
        for child in ast.iter_child_nodes(node):
            new_scope = scope
            if isinstance(child, ast.For):
                names = {n.id for n in ast.walk(child.target) if isinstance(n, ast.Name)}
                if names >= {"name", "target", "pattern", "replacement", "tests"}:
                    iterator = ast.unparse(child.iter)
                    new_scope = "BEHAVIOR" if "BEHAVIOR_MUTATIONS" in iterator else "TEST"
            if isinstance(child, ast.Call) and child.args:
                is_print = isinstance(child.func, ast.Name) and child.func.id == "print"
                is_append = isinstance(child.func, ast.Attribute) and child.func.attr == "append"
                is_extend = isinstance(child.func, ast.Attribute) and child.func.attr == "extend"
                if is_print or is_append or is_extend:
                    kind = "print" if is_print else ("append" if is_append else "extend")
                    total_calls += 1
                    # ⭐ 结构证据: 这一行**引用到了哪些名字**（整个调用节点里的 Name）
                    names = frozenset(
                        n.id for n in ast.walk(child) if isinstance(n, ast.Name)
                    )
                    for rendered in _render_all(child.args[0]):
                        if rendered.startswith("[verify]"):
                            out.append(
                                _OutputLine(
                                    scope=new_scope,
                                    kind=kind,
                                    text=rendered,
                                    names=names,
                                )
                            )
            walk(child, new_scope)

    walk(tree, "MODULE")
    return out, total_calls


def _script_output_lines() -> list[_OutputLine]:
    """只要行列表的便捷包装（口径自证用 `_scan_output()`）。"""
    return _scan_output()[0]


#: 行里**引用了哪个集合变量** ⇒ 它在报哪一类的事（结构证据，不是措辞）。
#: ⚠️ 用 **AST 名字集合**做判定，而不是"渲染文本里有没有这个子串" ——
#:   渲染会把实参抹掉 ⇒ 按文本子串分类会漏判（见上面「口径纪律 ②」）。
_REDUNDANCY_VARS = frozenset(
    {
        "test_anchor_skipped",
        "test_tests_skipped",
        "_missing_test_targets",
        "_red_skipped",
    }
)
_PARTIAL_VARS = frozenset(
    {
        "partial_coverage",
        "_partial_total",
        "_partial_files",
        "_absent",
    }
)
_BEHAVIOR_VARS = frozenset(
    {
        "anchor_skipped",
        "tests_skipped",
        "target_missing_skipped",
        "_missing_behavior_targets",
        "_skipped_total",
        "_verified",
    }
)


def _scope_of(line: _OutputLine) -> str:
    """这一行在报哪一类的事 —— **结构证据**（引用了哪个名字 / 在哪个循环）。

    ⚠️ 判定顺序要紧: **部分覆盖优先于"在行为循环里"** ——
    「这条变异只跑了部分用例」那行**就在**行为循环内，但它报的是**部分覆盖**
    （性质已被验证，只是覆盖面少）⇒ 不该被当成"行为跳过"（否则会误判成盲区）。
    """
    if line.names & _REDUNDANCY_VARS or line.scope == "TEST":
        return "REDUNDANCY"
    if line.names & _PARTIAL_VARS:
        return "PARTIAL"
    if line.names & _BEHAVIOR_VARS or line.scope == "BEHAVIOR":
        return "BEHAVIOR"
    return "OTHER"


def test_no_line_says_skip_and_silently_escapes_the_gate():
    """提到"跳过"的行 ⇒ 要么**被闸门命中**，要么**前缀就不是** `[verify] ℹ️ `。

    不允许"说了跳过、却悄悄逃出闸门" ⇒ 那就是 **CI 绿着盲区**。
    ⭐ 这条**不是同义反复**: 若有人把 ci.yml 的模式改窄（例如只认 `跳过(`），
    明细行会掉出判定域 ⇒ **本条先红**。
    """
    rx = _gate_pattern()
    lines = _script_output_lines()
    assert lines, "一行输出都没扫到 —— 检查器本身失效（比漏报更危险）"
    for line in lines:
        if "跳过" not in line.text:
            continue
        if rx.search(line.text):
            continue  # 被命中 ✔
        assert not line.text.startswith("[verify] ℹ️ "), (
            "这行在闸门判定域内（ℹ️ 前缀）且提到'跳过'，却不会被命中 ⇒ 盲区: " + line.text
        )


def test_redundancy_lines_never_say_skip():
    """冗余断言分析的行**一律不许**含"跳过"。

    它的性质**已被验证**（该变异确实变红了），只是那项附加分析没做
    ⇒ 不该让 job 变红（否则语义与机械效果自相矛盾）。
    """
    lines = _script_output_lines()
    redundancy = [line for line in lines if _scope_of(line) == "REDUNDANCY"]
    assert redundancy, "一行冗余输出都没扫到 —— 检查器本身失效"
    offenders = [line.text for line in redundancy if "跳过" in line.text]
    assert offenders == [], (
        f"冗余分析的行含'跳过' ⇒ 闸门会因'附加分析没做'而误红: {offenders}"
    )


def test_behavior_scope_lines_in_gate_domain_must_say_skip():
    """行为作用域里、**在判定域内**的行**必须**含"跳过"。

    ⇒ 有人把某个行为跳过行的"跳过"去掉 ⇒ 闸门瞎了（盲区）⇒ **本条先红**。
    ⚠️ 部分覆盖那行**不含**"跳过"（它不该让 job 变红）⇒ 按**作用域**排除，不按措辞。
    """
    lines = _script_output_lines()
    in_domain = [line for line in lines if line.text.startswith("[verify] ℹ️ ")]
    assert in_domain, "一行判定域内的输出都没扫到 —— 检查器本身失效"
    offenders = [
        line.text
        for line in in_domain
        if _scope_of(line) == "BEHAVIOR" and "跳过" not in line.text
    ]
    assert offenders == [], (
        f"行为作用域的行在判定域内却不说'跳过' ⇒ 闸门抓不到它（盲区）: {offenders}"
    )


def test_gate_hit_count_is_derived_not_hardcoded():
    """闸门命中的行集合 **==** 行为作用域的跳过行集合，且条数 > 0。

    ⇒ ci.yml 注释里那个"N 行"**由代码算出来**（不是靠下一个人相信注释）。
    """
    rx = _gate_pattern()
    lines, total_calls = _scan_output()
    gated = sorted(line.text for line in lines if rx.search(line.text))
    behavior_skips = sorted(
        line.text
        for line in lines
        if _scope_of(line) == "BEHAVIOR" and rx.search(line.text)
    )
    assert gated == behavior_skips, (
        f"闸门命中 {len(gated)} 行，但行为作用域的跳过行是 {len(behavior_skips)} 行 "
        f"⇒ 两者必须一一对应（既不能漏抓，也不能误红）\n"
        f"  闸门命中: {gated}\n  行为跳过: {behavior_skips}"
    )
    assert gated, "闸门一条都命中不到 ⇒ 断言空转 = 假绿"
    # ⭐ 口径自证: **三个数都打出来**（办公室会话 ④ 的建议）——
    #   「调用数」与「[verify] 行数」是**两个不同的口径**（实参不是字符串字面量的调用
    #   如 print(out[-300:]) / lines.append(name) **算调用、不算行**）
    #   ⇒ 以后有人问"到底是 37 还是 60"，答案是**当场算出来的**，不是靠猜。
    assert len(lines) <= total_calls, (
        f"[verify] 行 {len(lines)} 行 > 输出调用 {total_calls} 个 ⇒ 扫描器口径坏了"
    )
    print(
        f"[guard] 输出调用 {total_calls} 个 / 其中 [verify] 开头的行 {len(lines)} 行 "
        f"/ 闸门命中 {len(gated)} 行（全部为行为作用域）"
    )


def test_gated_lines_never_mention_redundancy_or_partial_coverage():
    """闸门命中的行里**不许**出现"冗余"或"只跑了部分用例"。

    ⭐ 这是**按文本**判的一条，与 ④ 的**按结构**判互为**两条独立路径** ——
    同一件事两份表述，各自漂移时至少有一条还在。
    ⇒ 守的正是 ci.yml 注释里那句警告：
      "若给冗余/部分覆盖文案加回'跳过'二字 ⇒ 本闸门会误红"。
    ⚠️ 冗余分析项 / 部分覆盖的**性质其实已被验证**（只是覆盖面少了一部分）
      ⇒ 它们**不该**让 job 变红。
    """
    rx = _gate_pattern()
    lines = _script_output_lines()
    gated = [line.text for line in lines if rx.search(line.text)]
    assert gated, "闸门一条都命中不到 ⇒ 断言空转 = 假绿"
    offenders = [
        text
        for text in gated
        if "冗余" in text or "只跑了部分用例" in text
    ]
    assert offenders == [], (
        f"闸门命中了本不该红的行（冗余分析项 / 部分覆盖 ⇒ 性质已验证）: {offenders}"
    )


def test_no_duplicate_top_level_definitions():
    """同名顶层定义**只允许一个** —— 后者会**静默覆盖**前者。

    ⚠️ 实测踩过（2026-10-23）：⑨ 段把 `_gate_pattern` 又定义了一遍
    ⇒ 旧的那份被**静默覆盖**，而读代码的人以为在用旧的、实际跑的是新的
    ⇒ 「代码里写的是什么」与「跑起来的是什么」**对不上**，且**没有任何报错**。
    ⇒ 这条把"同名定义"变成**响亮的失败**。
    """
    path = Path(__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = [
        n.name
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    dupes = sorted({name for name in names if names.count(name) > 1})
    assert not dupes, f"同名顶层定义被静默覆盖了: {dupes}"

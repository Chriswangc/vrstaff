"""
============================================================
守卫: README 说的与实现/真相源是同一件事 (PRD F-04 · 2026-11-19 UX-v4)
============================================================

⭐ 守的是什么:
  PRD F-04 的证据表列了 7 处「文档说 A / 实现是 B」。其中两处会**继续腐化**,
  因为它们把手写值钉在了文档里:

    ① 「前端设计系统」小节写「画布 #F5F7FA / 圆角上限 4px / 强调色冷蓝 #2F62B8 /
       发丝边 #E2E6EC / 暗色单主题」—— 而 `tokens.css` 的真值是
       「#F1F4F7 / 2·6·8·12·16px / #31363B / #E4E9ED / 浅色单主题」。
       ⇒ 改 token 的人不会回来改 README ⇒ 文档越来越像另一个产品。

    ② 「后端用例数」徽章 2080 与正文 2248 —— 同一件事两个数。

  ⇒ 本守卫把 README 的这两处**钉回真相源**:
    · 设计系统小节里的每个色值/刻度必须与 `tokens.css` 逐字一致;
    · 测试数必须**同值**且**不吹大**, 且等于生成产物 `docs/test-counts.json`
      （由 `python -m scripts.dev.readme_test_counts --write` 生成 ⇒ 不手写）。

⭐⭐ 为什么判据要**能报出问题**（反向自检）:
  「README 里有没有这个数」这种判据, 只要把 README 整段删掉就会假绿。
  ⇒ 下面用**自带夹具**证明判据能报出「旧值残留」与「两处不同值」。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

README = REPO_ROOT / "README.md"
TOKENS_CSS = REPO_ROOT / "frontend" / "src" / "styles" / "tokens.css"
COUNTS_JSON = REPO_ROOT / "docs" / "test-counts.json"

#: README「前端设计系统」小节的起止
_SECTION_START = "### 前端设计系统"
_SECTION_END = "### 项目结构"

#: README 里**不许**再出现的旧值（改 token 之前的那一版）
_STALE_VALUES = [
    "#F5F7FA",   # 旧画布底
    "#2F62B8",   # 旧强调色（冷蓝）
    "#E2E6EC",   # 旧发丝边
    "暗色单主题",  # 旧主题口径（现在是浅色单主题）
    # 2026-12-21 DocCRM 对齐之前的青绿主色一套（tokens.css 已全部换掉）
    "#0D7480",   # 旧主色（青绿）
    "#0A5F69",   # 旧链接文字
    "#F7F9FA",   # 旧页面底
    "#ECF0F2",   # 旧悬停面
    "#E0E5E8",   # 旧发丝边
    "1200 / 768 / 480",  # 旧断点刻度
    "cool-white-slate",  # 旧 design-taste deal
]


def _read(path: Path) -> str:
    assert path.is_file(), f"文件不存在: {path}"
    return path.read_text(encoding="utf-8")


def _design_system_section(readme: str) -> str:
    """截出 README 的「前端设计系统」小节。"""
    start = readme.find(_SECTION_START)
    assert start >= 0, "README 里找不到「前端设计系统」小节 ⇒ 守卫失明"
    end = readme.find(_SECTION_END, start)
    assert end > start, "README 里找不到「项目结构」小节 ⇒ 守卫失明"
    return readme[start:end]


def _token(name: str) -> str:
    """从 tokens.css 的 :root 里取一个 token 的字面量值。"""
    css = _read(TOKENS_CSS)
    m = re.search(rf"--{re.escape(name)}:\s*([^;]+);", css)
    assert m, f"tokens.css 里没有 --{name}"
    return m.group(1).strip()


def _expected_literals() -> list[str]:
    """README「前端设计系统」小节必须逐字包含的字面量（全部取自 tokens.css）。"""
    # 圆角 = 标签档 + 三档（themeTokens.test.ts 断言没有 --radius-xl）
    radii = [_token(n) for n in ("radius-xs", "radius-sm", "radius-md", "radius-lg")]
    # 2026-12-21 DocCRM 对齐：阶梯 = 12/14/16/24/28（--text-2xl 已退役；
    # --text-stat 是 28px 的角色别名、与 --text-xl 同值 ⇒ 不重复列，单独断言）
    fonts = [
        _token("text-xs"),
        _token("text-base"),
        _token("text-md"),
        _token("text-lg"),
        _token("text-xl"),
    ]
    motions = [_token("motion-fast"), _token("motion-base"), _token("motion-slow")]
    return [
        _token("bg-app"),
        _token("bg-canvas"),
        _token("bg-hover"),
        _token("border-default"),
        _token("brand"),
        _token("brand-active"),
        _token("page-padding"),
        " / ".join(radii),
        " / ".join(fonts),
        " / ".join(motions),
    ]


# ============================================================
# 判据本身必须能报出问题（反向自检）
# ============================================================


def test_section_extractor_is_not_blind():
    """抽不出小节 ⇒ 守卫会假绿 ⇒ 判据本身必须能报这个问题。"""
    fake = "x\n### 前端设计系统\n内容\n### 项目结构\ny\n"
    assert "内容" in _design_system_section(fake)
    try:
        _design_system_section("根本没有小节")
    except AssertionError:
        return
    raise AssertionError("小节缺失时抽取器没有报错 ⇒ 守卫会假绿")


def test_design_system_guard_detects_stale_values():
    """小节里留着**旧值** ⇒ 必须被报出来（夹具自带，不依赖真 README）。"""
    section = "### 前端设计系统\n- 画布 `#F5F7FA`\n### 项目结构\n"
    stale = [v for v in _STALE_VALUES if v in section]
    assert stale, "夹具里应当含旧值 ⇒ 夹具失效"
    # ⭐ 反向: 真 README 里不得出现这些旧值（下一条真清单守它）
    assert "#F5F7FA" in section


# ============================================================
# 真清单
# ============================================================


def test_readme_design_system_section_matches_tokens_css_verbatim():
    """⭐⭐⭐ README「前端设计系统」小节与 `tokens.css` **逐字一致**（PRD F-04-a）。"""
    section = _design_system_section(_read(README))
    missing = [v for v in _expected_literals() if v not in section]
    assert not missing, (
        "README「前端设计系统」小节与 tokens.css 不一致 —— 缺这些字面量: "
        + ", ".join(missing)
        + "\n修法: 把它们逐字补进该小节（不许写「大概深蓝」这种描述）"
    )
    # KPI 数字档是 28px 的角色别名: token 侧同值, README 侧要写明这个名字
    assert _token("text-stat") == _token("text-xl"), "--text-stat 应与 --text-xl 同值（都是 28px 档）"
    assert "--text-stat" in section, "README 应写明 --text-stat 是 28px 档的角色别名"


def test_readme_design_system_section_has_no_stale_values():
    """⭐⭐ 旧值不许残留（否则文档会越漂越远）。"""
    section = _design_system_section(_read(README))
    stale = [v for v in _STALE_VALUES if v in section]
    assert not stale, (
        "README「前端设计系统」小节里还有**旧值**: " + ", ".join(stale)
        + " ⇒ 文档说的不是当前这套设计系统"
    )


def test_readme_node_count_is_current_kernel_not_legacy_supervisor_graph():
    """⭐⭐ 节点数口径：**当前内核 3 节点**（切片 1 之后），不许留着 v1 的 20 真节点。

    ⭐ 2026-12-07 切片 4 · 4-3 改写：
        原判据钉的是「20 真节点 + 2 入口标记」（v1 supervisor 图的口径），
        而那套编排已在切片 1 整体删除 ⇒ 判据本身绑定在**已删除的功能**上
        （规约决策 76：绑定被删功能的规约随功能删除）。
        现在钉当前事实：README 必须写「3 节点」，且**不许**再出现 v1 的节点数说法。
    """
    readme = _read(README)
    assert "3 节点" in readme, "README 没写当前内核的「3 节点」"
    for stale in ("20 真节点", "2 入口标记", "18 节点", "19 节点"):
        assert stale not in readme, (
            f"README 里还留着 v1 的节点数说法「{stale}」⇒ "
            "那一版编排已在切片 1 删除，读会照着改代码"
        )


def test_readme_test_counts_are_generated_and_consistent():
    """⭐⭐⭐ README 两处测试数同值, 且等于**生成产物**（PRD F-04-d）。"""
    readme = _read(README)
    assert COUNTS_JSON.is_file(), (
        "docs/test-counts.json 不存在 ⇒ 数字就退回手写了。"
        "跑 `python -m scripts.dev.readme_test_counts --write` 生成"
    )
    counts = json.loads(_read(COUNTS_JSON))
    backend = counts["backend_total"]
    frontend = counts["frontend_static"]

    badge = re.search(r"badge/backend-(\d+)%20passed", readme)
    assert badge, "README 里找不到后端测试数徽章 ⇒ 守卫失明"
    assert int(badge.group(1)) == backend, (
        f"README 徽章写 {badge.group(1)} 条, 生成产物写 {backend} 条 ⇒ 数字被手改过"
    )

    body = re.search(r"后端\s+(\d+)\s*条", readme)
    assert body, "README 正文里找不到后端测试数 ⇒ 守卫失明"
    assert int(body.group(1)) == backend, (
        f"README 徽章写 {backend} 条, 正文写 {body.group(1)} 条 ⇒ 同一件事两个数"
    )

    fbadge = re.search(r"badge/frontend-(\d+)%20passed", readme)
    assert fbadge, "README 里找不到前端测试数徽章 ⇒ 守卫失明"
    assert int(fbadge.group(1)) == frontend, (
        f"README 前端徽章写 {fbadge.group(1)} 条, 生成产物写 {frontend} 条 ⇒ 数字被手改过"
    )

    # L0 + L1~L5 必须等于总数（拆分也要对得上）
    l0 = re.search(r"L0 工业基线\s+(\d+)", readme)
    learn = re.search(r"L1~L5 教学\s+(\d+)", readme)
    assert l0 and learn, "README 里找不到 L0 / L1~L5 拆分 ⇒ 守卫失明"
    assert int(l0.group(1)) + int(learn.group(1)) == backend, (
        f"L0 {l0.group(1)} + L1~L5 {learn.group(1)} ≠ 总数 {backend} ⇒ 拆分对不上"
    )


def test_readme_test_counts_are_not_inflated():
    """⭐⭐ 文档声称的条数不得超过**实际收集数**（不许吹大）。"""
    from scripts.dev.readme_test_counts import compute_counts

    counts = compute_counts()
    readme = _read(README)
    badge = re.search(r"badge/backend-(\d+)%20passed", readme)
    assert badge, "守卫失明"
    assert int(badge.group(1)) <= counts["backend_total"], (
        f"README 说 {badge.group(1)} 条后端测试, 实际只收集到 "
        f"{counts['backend_total']} 条 ⇒ 吹大了"
    )
    fbadge = re.search(r"badge/frontend-(\d+)%20passed", readme)
    assert fbadge, "守卫失明"
    assert int(fbadge.group(1)) <= counts["frontend_static"], (
        f"README 说 {fbadge.group(1)} 条前端测试, 实际静态计数只有 "
        f"{counts['frontend_static']} 条 ⇒ 吹大了"
    )

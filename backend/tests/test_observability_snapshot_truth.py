"""
================================================================
8-S: 观测面板的**演示档快照**必须是真的 (声明侧 ⇄ 推导侧)
================================================================

批次 8-S (2026-10-31) 的主题 —— **面板宣称的东西必须是真的**。

实测坐实三条活缺陷 (全部在观测页的演示档面板上):

① **G-52 点名了一个不存在的守卫**
   `GUARD_SNAPSHOT` 里写着 `demoBadgeGuard.test.ts` —— 该文件**不存在**
   (真身是 `frontend/tests/demoBadgeGuard.test.tsx`) ⇒
   面板展示的是一个**不存在的守卫**, 而没有任何守卫校验这件事。

② **G-53 描述已腐化**
   `messageDock.test.tsx` 那条写的是「右下角浮动消息面板存在性」——
   而那个守卫现在守的是「FAB 常驻 / 点 FAB 开通知抽屉 / 点通知不跳页」,
   源码里早已没有"浮动消息面板" ⇒ 面板在**转述一个已经改掉的性质**。

③ **G-54 「用例总数」没有任何守卫覆盖**
   快照里的注释写着「有 docs 守卫钉着」—— 那条 docs 守卫
   (`tests/test_slice4_docs_guard.py`，2026-12-07 起接替已退役的
   `test_docs_interview_numbers_guard.py`) 钉的是 AGENTS.md / 架构文档 / 术语表,
   **不覆盖这一份** ⇒ 数字腐化了也没人红。

⇒ 本文件把「面板宣称的东西」与「文件里真有的东西」**对账**:
  · 声明侧 = `frontend/src/components/pages/ObservabilityPage.tsx` 的两个常量;
  · 推导侧 = `specs/evaluation-golden-set.json` 的 `golden_set` 长度
            + `frontend/tests/` 下那些守卫文件的**真实用例标题**。
  两个**独立来源**, 不互为副本。

⚠ 判据住在**共享模块** `tests/render_points.py` 里(不在本文件) ——
  变异注册表里有**直接改测试文件**的变异 ⇒ 判据若与测试文件同生共死,
  变异"顺手"把判据改弱, 变异就变成 no-op (7-X 实测踩过)。
  ⇒ 本文件只做**接线** + **反向自检**。

⚠ 反向自检是**逐条**的: 每条正向断言都要有一条"把它弄坏, 它就该红"的用例。
  否则"断言自己" —— 判据压根咬不住任何东西, 也会一直绿。
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests import render_points as rp  # noqa: E402

OBS_PAGE_REL = "components/pages/ObservabilityPage.tsx"
OBS_PAGE = rp.FRONTEND_SRC / OBS_PAGE_REL


def _page_src() -> str:
    return OBS_PAGE.read_text(encoding="utf-8")


def _golden_truth() -> int:
    """金标集**真值**条数 —— 推导侧来源。

    ⚠ 用后端自己的 resolver 而不是手抄路径 ——
      `paths.py` 的 docstring 明确写了: 数父目录会在导入路径含 `..` 时数错。

    ⭐ 2026-12-07 切片 4 · 4-4：真值源从遗留的
    `specs/evaluation-golden-set.json`（已删）换成**包**声明的那份
    （规约决策 53「黄金集随包走」）⇒ 面板上的数字对着**产品侧**的黄金集。
    """
    from app.evaluation.pack_golden import load_pack_golden_set

    return len(load_pack_golden_set())


def _claims(src: str | None = None):
    return rp.observability_snapshot_claims(src if src is not None else _page_src())


def _titles_for(claims):
    """把声明侧点名到的守卫文件解析成**真实用例标题**。

    ⚠ 文件不存在 ⇒ 该文件**不在**结果里(不是"标题为空") ⇒
      判据能把这两种情况分开说。
    """
    return rp.resolve_guard_titles([f for f, _ in claims.guards])


def _violations(src: str | None = None):
    claims = _claims(src)
    return rp.snapshot_claim_violations(
        claims,
        golden_total=_golden_truth(),
        guard_titles=_titles_for(claims),
    )


def _replace_once(src: str, old: str, new: str) -> str:
    """替换并断言**恰好命中一次**。

    ⭐ 为什么必须断言命中次数: 锚点漂移时(常量改名/搬家)这里会红,
      而不是"悄悄替掉 0 处/多处" ⇒ 反向自检自己先失效了都不知道。
    """
    n = src.count(old)
    assert n == 1, f"反向自检的锚点 {old!r} 命中 {n} 次(应为 1) ⇒ 锚点漂移了"
    return src.replace(old, new)


# ============================================================
# 正向: 三条活缺陷各有一条
# ============================================================


def test_t1_golden_total_matches_pack_golden_set():
    """T1 「用例总数」== **包**黄金集真值 (G-54: 此前**没有任何守卫**覆盖这个数字)。

    ⚠ 声明侧 = 面板里写的字符串; 推导侧 = **包**声明的黄金集
      （`packs/<id>/eval/golden.yaml`，切片 4 · 4-4 之后）
      的 `golden_set` 长度。两个**独立来源** ⇒ 数字腐化了它就红。
    """
    claims = _claims()
    vs = rp.snapshot_claim_violations(
        claims, golden_total=_golden_truth(), guard_titles=None
    )
    bad = [v for v in vs if v.kind == "golden_total"]
    assert not bad, "\n".join(v.message for v in bad)


def test_t2_every_named_guard_file_really_exists():
    """T2 面板点名的每个守卫文件都**真实存在** (G-52: `demoBadgeGuard.test.ts` 不存在)。

    ⚠ 判据是"文件在磁盘上", 不是"文件里有什么" —— 后者是 T3 的事。
    """
    claims = _claims()
    titles = _titles_for(claims)
    vs = rp.snapshot_claim_violations(claims, golden_total=None, guard_titles=titles)
    bad = [v for v in vs if v.kind == "guard_missing"]
    assert not bad, "\n".join(v.message for v in bad)


def test_t3_guard_desc_matches_a_real_test_title():
    """T3 每条描述都落在该守卫文件里**某条真实用例标题**上 (G-53: 描述已腐化)。

    ⚠ 判据是**子串**(归一化后) ⇒ 允许面板做"忠实摘录"(改标点/去 `**` 强调),
      但不许转述一个那条守卫现在**不守**的性质。
    """
    claims = _claims()
    titles = _titles_for(claims)
    vs = rp.snapshot_claim_violations(claims, golden_total=None, guard_titles=titles)
    bad = [v for v in vs if v.kind in ("guard_desc", "claim_too_short")]
    assert not bad, "\n".join(v.message for v in bad)


def test_t4_snapshot_claims_have_no_violation_at_all():
    """T4 总闸: 上面三种红因一个都不许有。"""
    vs = _violations()
    assert not vs, "\n".join(f"[{v.kind}] {v.message}" for v in vs)


def test_t5_every_pass_row_on_the_panel_is_parsed():
    """T5 面板上每一条 PASS 都被解析成了 (文件, 描述)。

    ⚠ 为什么需要这条: 解析器的行正则若**默默漏掉**某些行(比如新加的一行
      文件名格式不同), 那 T2/T3 就只检查了**一部分**行 ⇒ 覆盖度看起来是全的。
      ⇒ 这里拿"面板上的 PASS 行数"与"解析出来的条数"对账。
    """
    src = _page_src()
    block = rp.extract_js_block(src, "const GUARD_SNAPSHOT")
    pass_rows = sum(
        1 for lit in rp.js_string_literals(block) if lit.startswith("PASS ")
    )
    claims = _claims(src)
    assert pass_rows > 0, "面板上一条 PASS 都没有 ⇒ 守卫报表是空的(锚点漂移?)"
    assert len(claims.guards) == pass_rows, (
        f"面板上有 {pass_rows} 条 PASS, 解析出来 {len(claims.guards)} 条 ⇒ "
        "有行没被解析到(⇒ T2/T3 只覆盖了一部分)"
    )


# ============================================================
# 反向自检: 每条正向断言, 都要能证明自己会红
# ============================================================


def test_t6_reverse_broken_golden_total_is_caught():
    """反向: 把「用例总数」改成一个错的数 ⇒ 必须报 `golden_total`。

    ⚠️ 现值**从面板上现读**，不写死：黄金集条数一变（14 → 16 …）写死的锚点就漂移，
      这条反向自检会在「什么都没坏」的时候红。
    """
    src = _page_src()
    found = re.search(r"label: '用例总数', value: '(\d+)'", src)
    assert found, "面板上找不到「用例总数」这一项 ⇒ 反向自检的锚点漂移了"
    broken = _replace_once(
        src, found.group(0), f"label: '用例总数', value: '{int(found.group(1)) + 1}'"
    )
    vs = rp.snapshot_claim_violations(
        _claims(broken), golden_total=_golden_truth(), guard_titles=None
    )
    kinds = {v.kind for v in vs}
    assert "golden_total" in kinds, f"数字改成错的却没报 golden_total ⇒ 判据瞎了: {vs}"


def test_t7_reverse_missing_guard_file_is_caught():
    """反向: 把一个守卫文件名改成**不存在的** ⇒ 必须报 `guard_missing`。

    ⚠ 这一条正是 G-52 的**同款变异**: 真实缺陷就是文件名后缀写错。
    """
    broken = _replace_once(
        _page_src(), "demoBadgeGuard.test.tsx", "demoBadgeGuard.test.ts"
    )
    claims = _claims(broken)
    vs = rp.snapshot_claim_violations(
        claims, golden_total=None, guard_titles=_titles_for(claims)
    )
    kinds = {v.kind for v in vs}
    assert "guard_missing" in kinds, f"文件名不存在却没报 guard_missing ⇒ 判据瞎了: {vs}"


def test_t8_reverse_rotten_guard_desc_is_caught():
    """反向: 把一条描述换回**腐化的那句** ⇒ 必须报 `guard_desc`。

    ⚠ 这一条正是 G-53 的**同款变异**: 描述说的是守卫已经不守的性质。
    """
    broken = _replace_once(
        _page_src(),
        "点击铃铛打开通知抽屉，不改变页面 URL",
        "右下角浮动消息面板存在性",
    )
    claims = _claims(broken)
    vs = rp.snapshot_claim_violations(
        claims, golden_total=None, guard_titles=_titles_for(claims)
    )
    kinds = {v.kind for v in vs}
    assert "guard_desc" in kinds, f"描述腐化了却没报 guard_desc ⇒ 判据瞎了: {vs}"


def test_t9_reverse_anchor_drift_is_caught():
    """反向: 把快照常量**改名** ⇒ 必须报 `anchor_drift`(不许静默通过)。

    ⭐ 这条守的是 8-Q「锚点漂移是静默失效」: 常量一改名, 抽取器返回空,
      若判据把"空"当"没问题" ⇒ 守卫从此再也不会红, 而且没有任何症状。
    """
    broken = _replace_once(
        _page_src(), "const GOLDEN_SNAPSHOT", "const GOLDEN_SET_SNAPSHOT"
    )
    vs = rp.snapshot_claim_violations(
        _claims(broken), golden_total=_golden_truth(), guard_titles=None
    )
    kinds = {v.kind for v in vs}
    assert "anchor_drift" in kinds, f"常量改名却没报 anchor_drift ⇒ 判据瞎了: {vs}"


def test_t10_parameterized_titles_are_not_treated_as_literal_titles():
    """判据自身的边界: 参数化标题**不算**真实用例标题。

    ⭐ 为什么: `it.each(DEMO_PAGES)('%s 使用 DemoBadge', ...)` 里的
      `%s` 不是任何一条真实用例的标题; 模板字符串同理。
      ⇒ 若把它们算进去, 判据就能被"一个泛泛的模板串"骗过。
    """
    src = (
        "it('真实标题', () => {})\n"
        "it.each(DEMO_PAGES)('%s 使用 DemoBadge', (rel) => {})\n"
        "it(`--${t} 在各表面 ≥ 4.5:1`, () => {})\n"
        "it.skip('跳过的也是真实的用例标题', () => {})\n"
    )
    titles = rp.frontend_guard_titles(src)
    assert "真实标题" in titles
    assert "跳过的也是真实的用例标题" in titles
    assert not any("%s" in t for t in titles), "参数化模板被当成了字面标题"
    assert not any("${" in t for t in titles), "模板字符串被当成了字面标题"


def test_t11_normalize_keeps_cjk_but_drops_punctuation():
    """判据自身的边界: 归一化保留汉字, 丢掉标点/强调标记。

    ⭐ 为什么: 面板里的描述是**摘录** —— 允许改标点、加空格、去 `**`。
      若归一化把汉字也删了 ⇒ 中文描述永远匹配不上 ⇒ 判据恒红(假红)。
    """
    n = rp._normalize_claim('tokens.css **没有** [data-theme="dark"] 覆盖块')
    assert "没有" in n and "覆盖块" in n
    assert "*" not in n and "[" not in n and '"' not in n
    assert len(n) >= rp.MIN_CLAIM_LEN, f"归一化后只剩 {len(n)} 字 ⇒ 短描述会被误判"


def test_t12_short_description_is_rejected():
    """反向: 一句短到能落进**任何**标题的描述 ⇒ 必须报 `claim_too_short`。

    ⭐ 为什么要这条: 判据是「描述 ⊆ 某条真实用例标题」——
      一句「渲染」能落进任何标题 ⇒ 判据静默失明(它咬不住任何东西却一直绿)。
    """
    claims = rp.SnapshotClaims(
        golden_total=None, guards=(("themeTokens.test.ts", "渲染"),)
    )
    titles = rp.resolve_guard_titles(["themeTokens.test.ts"])
    vs = rp.snapshot_claim_violations(claims, golden_total=None, guard_titles=titles)
    kinds = {v.kind for v in vs}
    assert "claim_too_short" in kinds, f"短描述没被拦下 ⇒ 判据会被泛泛描述骗过: {vs}"

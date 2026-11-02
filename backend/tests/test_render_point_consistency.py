"""
================================================================
8-Q 守卫: 渲染点**推导式**不变量 + 族性质(效果级)
================================================================
批次 8-Q (2026-10-31) 的主题 —— **同一份数据的每个渲染点都要同一口径**。

⭐ 本文件解决的是一个**反复复发**的缺陷族:
  · 8-F: 8-F 修好了「我没权限看 ≠ 没有待办」在**审批中心**,
    而**通知抽屉**是同一份数据的第三个渲染点 ⇒ 那里失效;
  · 8-N: 修了任务台/员工工作台/编排页三处的 actor, **漏了第三个渲染点**;
  · 8-O: 把 actor 补上了, 但**状态枚举**在编排页仍然是裸英文;
  · 8-P: 把统计窗口统一了, 但守卫里**手写了两个渲染点**。

⭐⭐ 根因不是"忘了改", 而是**守卫钉的是「已知的渲染点」**:
  8-O 建的 T6 不变量判据是「该组件**被某个测试 import 过**」——
  而 8-Q 查出的活缺陷(编排页摊裸英文状态)恰恰**既在清单里、又被 import 过**
  ⇒ 那条判据**结构上就抓不到它**。

⇒ 本文件把判据换成三层:
  ① **推导式**: 渲染点从源码**推导**出来, 手写清单必须与推导结果一致
     (清单漂移 ⇒ 红);
  ② **效果级**: 每个推导出的渲染点都必须**走该族的真相源**(标签表 / 显示名 /
     后端下发的字段) —— 打在"这个渲染点有没有走真相源", 不是打在
     "有人碰过这个文件";
  ③ **元守卫**: 渲染点清单**只许**住在 tests/render_points.py 一处
     (散落的硬编码路径 ⇒ 红) —— 防止"抄 N 份"再漂移。

每条用例都必须能变红 —— 见 backend/scripts/dev/verify_e2e_catches_regressions.py
的 [8-Q] 条目。
================================================================
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests import render_points as rp  # noqa: E402

TESTS_DIR = Path(__file__).resolve().parent


# ============================================================
# ① 推导式: 手写清单必须与推导结果一致
# ============================================================

class TestRenderPointInventory:
    @pytest.mark.parametrize("family_name", sorted(rp.FAMILIES))
    def test_t1_declared_list_equals_derived(self, family_name: str):
        """⭐⭐⭐ 声明的渲染点清单必须**等于**从源码推导出来的结果。

        背景: 8-O 的 APPROVAL_CONSUMERS 漂移过一次 —— 8-P 把 MessageDock 改成
        读纯函数 `pendingApprovalCount` 之后, 旧正则再也扫不到它 ⇒
        清单判成「已不消费」。⇒ 手写清单若不与推导对账, 漂移是必然事件。
        """
        fam = rp.FAMILIES[family_name]
        derived = rp.derived_consumers(fam)
        declared = rp.declared_consumers(fam)
        assert derived == declared, (
            f"族 `{family_name}` 的渲染点清单与推导结果不一致:\n"
            f"  只有推导有(清单漏登记): {sorted(derived - declared)}\n"
            f"  只有清单有(已经不再消费了): {sorted(declared - derived)}\n"
            f"⇒ 新增渲染点必须登记, 不再消费的必须从清单里删掉。"
        )

    @pytest.mark.parametrize("family_name", sorted(rp.FAMILIES))
    def test_t2_derivation_is_not_empty(self, family_name: str):
        """⭐⭐ 推导本身必须有效 —— 否则「清单 == 推导」是**空对空**, 恒绿。

        ⭐ 这是最危险的假绿形态: 扫描规则悄悄失效 ⇒ 推导结果变空 ⇒
        清单也被判成空 ⇒ 全绿 ⇒ 而实际上一个渲染点都没被检查。
        """
        fam = rp.FAMILIES[family_name]
        derived = rp.derived_consumers(fam)
        assert derived, (
            f"族 `{family_name}` 一个渲染点都没扫到 ⇒ 锚规则失效(会假绿)"
        )
        assert len(derived) >= fam.min_render_points, (
            f"族 `{family_name}` 只扫到 {len(derived)} 个渲染点 "
            f"(至少应有 {fam.min_render_points} 个) —— "
            f"它本来就该有多个(同一份数据被多个组件渲染)"
        )


# ============================================================
# ② 效果级: 每个渲染点都必须走该族的真相源
# ============================================================

_PROPERTY_CASES = [
    (family_name, prop.name)
    for family_name, fam in sorted(rp.FAMILIES.items())
    for prop in fam.properties
]


class TestRenderPointProperties:
    @pytest.mark.parametrize(
        ("family_name", "prop_name"), _PROPERTY_CASES, ids=lambda v: str(v)
    )
    def test_t3_every_render_point_satisfies_family_property(
        self, family_name: str, prop_name: str
    ):
        """⭐⭐⭐ 每个渲染点都必须满足该族的性质 —— 打**效果**, 不打「有人碰过」。

        ⭐ 这条是 8-O 那条弱判据的替代品:
        旧判据 = 「该组件被某个测试 import 过」
        (而 8-Q 查出的活缺陷恰恰**既在清单里、又被 import 过**)
        新判据 = 「该渲染点**真的走了该族的真相源**」
        """
        fam = rp.FAMILIES[family_name]
        prop = next(p for p in fam.properties if p.name == prop_name)
        for rel in sorted(rp.derived_consumers(fam)):
            problems = rp.property_violations(prop, rp.frontend_source(rel))
            assert not problems, (
                f"族 `{family_name}` 的渲染点 `{rel}` 违反了性质「{prop_name}」:\n"
                + "\n".join(f"  · {m}" for m in problems)
            )


# ============================================================
# ③ 元守卫: 清单只许住一处
# ============================================================

class TestNoScatteredRenderPointLists:
    def test_t4_no_hardcoded_render_point_paths_outside_shared_module(self):
        """⭐⭐⭐ 渲染点路径**只许**住在 `tests/render_points.py` 一处。

        背景: 8-O 的三份清单与 8-P 的那份分别住在两个测试文件里 ——
        而它们的手写内容**互不知道对方**, 于是各自漂移、各自漏点。
        ⇒ 本条把「清单」收编成**单一真相源**: 任何散落的硬编码渲染点路径
        都必须先登记到 render_points.py, 登记之后就被推导对账约束住。
        """
        known = rp.declared_paths()
        offenders: list[str] = []
        for path in sorted(TESTS_DIR.glob("test_*.py")):
            if path.name == Path(__file__).name:
                continue
            src = path.read_text(encoding="utf-8")
            for m in rp.RENDER_POINT_PATH_RE.finditer(src):
                literal = m.group(0).strip("'\"")
                if literal not in known:
                    offenders.append(f"{path.name}: {literal}")
        assert not offenders, (
            "这些测试文件里散落着硬编码的渲染点路径(未登记到 "
            "tests/render_points.py):\n  · " + "\n  · ".join(offenders)
            + "\n⇒ 渲染点清单只许住在共享模块一处 —— 否则抄 N 份就会各自漂移。"
        )

    def test_t5_shared_module_is_the_single_source(self):
        """⭐ 共享模块本身必须真的被用上(否则它就是摆设)。"""
        assert rp.FAMILIES, "render_points.py 里一个族都没有 ⇒ 它没被用上"
        assert len(rp.FAMILIES) >= 6, (
            f"只登记了 {len(rp.FAMILIES)} 个族 ⇒ 覆盖是不是漏了?"
        )
        for name, fam in rp.FAMILIES.items():
            assert fam.declared, f"族 `{name}` 没有声明渲染点清单"
            assert fam.anchor.pattern, f"族 `{name}` 没有推导锚"


# ============================================================
# ④ 推导规则自身的自检 (2026-10-31 批次 8-T)
# ============================================================


class TestStoreReaderNamesRule:
    """⭐⭐⭐ 推导规则本身必须**证明自己能红**。

    背景 (8-T 实测): `store_reader_names()` 取函数体时找的是**下一个
    `export function `**, 而 store 的下一个顶层导出是
    `export const useWorkforceStore = create(...)`（**不是** function）
    ⇒ 找不到 ⇒ body 退化成「往后 1500 个字符」⇒ **扫进了整个 store 的初始状态**
    ⇒ `isAllTasksScope`（读**任务作用域**）被误判成「读审批数据的纯函数」
    ⇒ 任何 import 它的视图都成了"审批渲染点" ⇒ 渲染点清单漂移
    ⇒ 两条守卫（T1 / T3）当场红。

    ⇒ 本类用**合成 store** 把这个 bug 原样复现一遍:
    规则若再退回到"只找下一个 `export function`", 下面 T7 立刻红。
    """

    @staticmethod
    def _write_store(root: Path, body: str) -> None:
        store = root / "stores" / "workforce.ts"
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(body, encoding="utf-8")

    def test_t6_real_reader_is_detected(self, tmp_path):
        """⭐⭐ 真的读审批数据的导出函数 ⇒ 必须被推导出来。"""
        self._write_store(
            tmp_path,
            "export function readsApprovals(state: any): number {\n"
            "  return state.approvalsTotal\n"
            "}\n"
            "export const useStore = create(() => ({}))\n",
        )
        names = rp.store_reader_names(
            "stores/workforce.ts", r"\bapprovals(Total|Scope)?\b", root=tmp_path
        )
        assert "readsApprovals" in names, (
            "真的读审批数据的导出函数没被推导出 ⇒ 锚点会扫不到它 ⇒ "
            "读它的视图会被判成「已不消费」⇒ 清单漂移(8-P 那次就是)"
        )

    def test_t7_unrelated_function_is_not_pulled_in(self, tmp_path):
        """⭐⭐⭐ **反向自检**: 不读审批数据的函数 ⇒ 必须**不被**推导出。

        这条**原样复现** 8-T 的 bug: 函数体后面紧跟的是
        `export const useStore = create(() => ({ approvals: [], ... }))`
        —— 旧规则会把那个初始状态算进函数体 ⇒ 误判成"审批读取者"。
        """
        self._write_store(
            tmp_path,
            "export function readsTasks(scope: any): boolean {\n"
            "  return !!scope\n"
            "}\n"
            "export const useStore = create(() => ({ approvals: [], approvalsTotal: 0 }))\n",
        )
        names = rp.store_reader_names(
            "stores/workforce.ts", r"\bapprovals(Total|Scope)?\b", root=tmp_path
        )
        assert "readsTasks" not in names, (
            "一个**不读**审批数据的函数被推导出「审批读取者」⇒ 推导规则的函数体"
            "截取边界越界了(扫进了后面的顶层导出)⇒ 8-T 的 bug 复现"
        )

    def test_t8_real_store_readers_are_exact(self):
        """⭐⭐ 真 store 上: 读审批的**必须**在, 不读审批的**必须**不在。

        这条钉的是 8-T 的**结论**本身:
        `isAllTasksScope` 读的是**任务作用域** ⇒ 它绝不能是"审批读取者"。
        """
        assert "pendingApprovalCount" in rp.APPROVAL_READER_NAMES, (
            "真 store 里读审批的纯函数没被推导出 ⇒ 锚点扫不到它 ⇒ 清单漂移"
        )
        assert "isAllTasksScope" not in rp.APPROVAL_READER_NAMES, (
            "`isAllTasksScope` 读的是**任务作用域**, 不是审批 ⇒ "
            "它被算成「审批读取者」⇒ 任何 import 它的视图都成了审批渲染点"
        )

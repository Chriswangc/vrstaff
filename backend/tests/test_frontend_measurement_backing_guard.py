"""
=============================================================
守卫: 前端用例级覆盖矩阵的**实测背书**层（2026-11-02, 批次 8-AE）
=============================================================

⭐ 为什么要有这条守卫（与前端那份 R1 守卫同源, 但语义**不同**）:
  `test_frontend_case_mutation_coverage_guard.py` 管的是
  「**声明**是否自洽」—— 用例登记的变异存不存在、挂没挂这个文件、是不是一对一。
  它**查不了**「声明是否**为真**」。

  8-AD 查出来的账: 37 个受管文件 / 360 条用例里,
  **156 条(43%)** 的声明**从未被任何一次实测碰过**
  ⇒ 清单上「有人认领」, 现实里「没人证明」。

  ⇒ 本守卫给前端矩阵补上**实测背书**, 与后端那份守卫的 R5/R6 同源:
    · 前端那份只能查「声明是否自洽」, 查不了「声明是否**为真**」
    · 有**实测制品** ⇒ 声明可以被**核对**, 不只是被检查格式

=============================================================
判据（三条 + 一组反向自检）
=============================================================
  R6'-a  **已背书必须为真**: 实测确实打红了这条用例 ⇒ 声明为真;
         实测打红的是**别的**用例 ⇒ 登记与实测不符 ⇒ 红。
  R6'-b  **未背书必须显式登记**: 没被实测证明的声明, 必须出现在清单的
         `_pending_measurement` 段（带理由）⇒ 否则红
         ⇒ **新增一条没人证明过的用例 ⇒ 本守卫立刻红**。
  R6'-c  **登记必须诚实**: 理由不许是占位符; 不许有孤儿登记;
         登记的变异名必须与矩阵里的声明一致;
         **已经被实测证明**的用例不许还留在待补测清单里
         （否则清单会变成垃圾桶, 缺口重新被藏起来）。

  R6'' 反向自检: 判据本身必须**能报出问题** ——
       造坏状态(漏登记 / 声明与实测冲突 / 占位符理由 / 孤儿登记 /
       过期登记 / 登记与声明对不上) ⇒ 必须报出问题; 造好状态 ⇒ 不报。
       ⭐⭐ 反向自检用**自带夹具**, 不用真清单（后端那份守卫的 7-AH 教训:
         「夹具的绿灯可能只是**恰好**没踩到耦合」⇒ 反向自检若依赖真清单的
         内容, 它就只在真清单「恰好长成某个形状」时才有效）。

=============================================================
⭐ 两个容易被忽略的口径
=============================================================
  ① **「过期」≠「谎报」**（8-AE 实测踩出来的关键区分）:
     8-AD 的 25 条新变异里, 有 3 条声明在实测快照里「查不到对应的打红记录」。
     逐条查下去才发现: **没有一条是谎报** —— 全部是
     「用例**改名**了」/「用例**搬到别的文件**了」⇒ 实测记录没错, 是声明指向的用例变了。
     ⇒ 若把过期当谎报, 守卫会对**三条诚实的声明**报红
       ⇒ 守卫一旦「对诚实的东西报错」, 就会被调低权重, 最后谁都不看它。
     ⇒ 过期**不判红**, 而是进 R6'-b 等复测。

  ② **待补测清单是派生的, 不是手写的**:
     手写的清单会漂 ⇒ 漂了以后「没人证明」又被藏回抽屉里
     ⇒ 变成一份「看起来很全、实际什么都没说」的账。
     ⇒ 由 `python -m scripts.dev.frontend_case_measurement write-pending` 从
       「实测记录 + 当前测试文件」重新算出来, 本守卫核对两者**逐项一致**。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 判定层把「未背书」也当成「已背书」⇒ R6'-b 全红
  · 判定层把「过期」当成「谎报」⇒ 那 3 条诚实声明被误判 ⇒ 红
  · 占位符检查恒为假 ⇒ R6'-c 的占位符那一条形同虚设 ⇒ 红
  · 清单里删掉一条登记 ⇒ R6'-b 红
=============================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev import frontend_case_measurement as fcm  # noqa: E402

#: 夹具用的前端测试文件（真仓库里存在, 且用例数够少）
_FIXTURE_REL = "tests/approvalDecideFeedback.test.ts"


# ------------------------------------------------------------
# 夹具 —— **自带**, 与真清单解耦
# ------------------------------------------------------------


def _fixture_quad():
    """造一套**自洽**的夹具: 矩阵 / 实测记录 / 待补测清单 —— 三者由同一批用例生成。

    ⭐ 为什么要自带夹具（后端那份守卫的 7-AH 教训）:
      反向自检若依赖**真清单**的内容, 它就只在真清单「恰好长成某个形状」时才有效
      ⇒ 真清单一变, 自检可能变成「永远绿」或「永远红」, 而没人看得出来。
    """
    live = fcm.live_cases(fcm.FRONTEND_ROOT, _FIXTURE_REL)
    names = sorted(live)
    assert len(names) >= 3, "夹具文件里用例不足三条 ⇒ 夹具失效"
    backed_case, blind_case, other_case = names[0], names[1], names[2]
    backed_label = "夹具变异::已背书"
    blind_label = "夹具变异::未背书"
    manifest = {_FIXTURE_REL: {backed_case: backed_label, blind_case: blind_label}}
    measurements = {
        backed_label: {
            "cases": {f"{_FIXTURE_REL} > {backed_case}"},
            "verdicts": {"red"},
            "sources": {"夹具"},
        }
    }
    pending = [
        {
            "file": _FIXTURE_REL,
            "case": blind_case,
            "label": blind_label,
            "state": fcm.UNMEASURED,
            "reason": "夹具: 这条变异没有实测记录 ⇒ 需补测",
        }
    ]
    return manifest, measurements, pending, {
        "backed_case": backed_case,
        "backed_label": backed_label,
        "blind_case": blind_case,
        "blind_label": blind_label,
        "other_case": other_case,
    }


# ------------------------------------------------------------
# R6' 判据本身必须能报出问题（反向自检）
# ------------------------------------------------------------


def test_measurement_fixture_itself_is_healthy():
    """⭐ 夹具**自己**必须是健康的 —— 否则「能报出问题」可能只是因为「到处都在报」。"""
    manifest, measurements, pending, _ = _fixture_quad()
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems == [], f"夹具本身有问题, 反向自检就不可信: {problems}"


def test_detects_unmeasured_case_without_registration():
    """未背书的用例**没登记**进待补测清单 ⇒ 必须报出来（R6'-b 的主判据）。"""
    manifest, measurements, _pending, _ = _fixture_quad()
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, [])
    assert problems, "漏登记的用例必须被报出来"
    assert any("既没有被实测证明过" in p for p in problems), problems


def test_detects_claim_contradicted_by_measurement():
    """实测打红的是**别的**用例 ⇒ 声明与实测直接冲突 ⇒ 必须报出来（R6'-a）。"""
    manifest, measurements, pending, fx = _fixture_quad()
    measurements[fx["backed_label"]]["cases"] = {f"{_FIXTURE_REL} > {fx['other_case']}"}
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems, "与实测冲突的声明必须被报出来"
    assert any("登记与实测不符" in p for p in problems), problems


def test_renamed_case_is_stale_not_contradiction():
    """⭐⭐ 实测指向的用例**已改名/已迁移** ⇒ 判「过期需复测」, **不**判「谎报」。

    ⭐ 这是 8-AE 实测踩出来的关键区分: 8-AD 的 25 条里有 3 条声明在快照里
      「查不到对应打红记录」—— 逐条查下去**没有一条是谎报**, 全部是
      「用例改名了」/「用例搬到别的文件了」。
      ⇒ 若把过期当谎报, 守卫会对**三条诚实的声明**报红
      ⇒ 守卫一旦对诚实的东西报错, 就会被调低权重, 最后谁都不看它。
    """
    manifest, measurements, pending, fx = _fixture_quad()
    # 把实测记录里的用例名换成一个**当前不存在**的名字 ⇒ 模拟「用例被改名」
    measurements[fx["backed_label"]]["cases"] = {f"{_FIXTURE_REL} > 用例已被改名的老名字"}
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert not any("登记与实测不符" in p for p in problems), (
        f"改名造成的证据过期被误判成谎报: {problems}"
    )
    assert any("既没有被实测证明过" in p for p in problems), problems


def test_detects_placeholder_reason():
    """登记的理由是占位符（「待补」「TODO」）⇒ 必须报出来（R6'-c）。"""
    manifest, measurements, pending, _fx = _fixture_quad()
    pending[0]["reason"] = "待补"
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems, "占位符理由必须被报出来"
    assert any("占位符" in p for p in problems), problems


def test_detects_orphan_pending_entry():
    """清单里登记了矩阵中不存在的用例 ⇒ 必须报出来（孤儿登记）。"""
    manifest, measurements, pending, fx = _fixture_quad()
    pending.append(
        {
            "file": _FIXTURE_REL,
            "case": "矩阵里根本没有的用例",
            "label": fx["blind_label"],
            "state": fcm.UNMEASURED,
            "reason": "夹具: 孤儿登记",
        }
    )
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems, "孤儿登记必须被报出来"
    assert any("孤儿登记" in p for p in problems), problems


def test_detects_stale_pending_entry():
    """已被实测证明的用例**还留在**待补测清单里 ⇒ 必须报出来（R6'-c）。"""
    manifest, measurements, pending, fx = _fixture_quad()
    pending.append(
        {
            "file": _FIXTURE_REL,
            "case": fx["backed_case"],
            "label": fx["backed_label"],
            "state": fcm.UNMEASURED,
            "reason": "夹具: 已经证明过却还登记着",
        }
    )
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems, "过期的待补测登记必须被报出来"
    assert any("清单过期" in p for p in problems), problems


def test_detects_pending_label_mismatch():
    """登记的变异名与矩阵里的声明对不上 ⇒ 必须报出来（R6'-c）。"""
    manifest, measurements, pending, _fx = _fixture_quad()
    pending[0]["label"] = "夹具变异::另一条"
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems, "登记的变异名对不上必须被报出来"
    assert any("对不上" in p for p in problems), problems


def test_resolve_case_picks_longest_suffix():
    """⭐ `resolve_case` 必须取**最长后缀**匹配 —— 否则含 ` > ` 的用例名会被切碎。

    形态: 用例名本身可以含 ` > ` ⇒ 按 ` > ` 切末段会切出碎片
    ⇒ 碎片在真实用例集合里找不到 ⇒ 被误判成「用例已消失」
    ⇒ 证据被误判成过期 ⇒ 守卫对一条**真实存在**的用例报「需复测」。
    """
    live = {"A", "B > A"}
    assert fcm.resolve_case("tests/x.test.tsx > s > B > A", live) == "B > A"
    assert fcm.resolve_case("tests/x.test.tsx > s > A", live) == "A"
    assert fcm.resolve_case("tests/x.test.tsx > s > 查无此名", live) is None


# ------------------------------------------------------------
# R6': 真矩阵必须健康 + 待补测清单必须与事实一致
# ------------------------------------------------------------


def test_real_measurement_backing_is_healthy():
    """真清单 + 真实测记录 + 真待补测清单 ⇒ 必须 0 问题。

    ⭐ 这一条是「前端用例级盲区」的**常驻**防线:
      新加一条用例而忘了登记（且没有实测背书）⇒ 只有这条守卫会红。
    """
    manifest = fcm.load_manifest()
    measurements = fcm.load_measurements()
    pending = fcm.load_pending()
    problems = fcm.measurement_problems(manifest, fcm.FRONTEND_ROOT, measurements, pending)
    assert problems == [], "前端实测背书层有问题:\n  - " + "\n  - ".join(problems)


def test_pending_list_matches_generated():
    """⭐ 待补测清单必须与**事实**一致（由脚本重新算一遍）。

    ⚠️ 为什么清单要**派生**而不是手写:
      手写的清单会漂 ⇒ 漂了以后「没人证明」又被藏回抽屉里
      ⇒ 变成一份「看起来很全、实际什么都没说」的账。
      ⇒ 由 `python -m scripts.dev.frontend_case_measurement write-pending` 重新生成,
        守卫核对两者**逐项一致** ⇒ 改清单而不改事实 ⇒ 立刻红。
    """
    manifest = fcm.load_manifest()
    measurements = fcm.load_measurements()
    expected = fcm.build_pending(manifest, fcm.FRONTEND_ROOT, measurements)
    actual = fcm.load_pending()
    only_actual = [(x.get("file"), x.get("case")) for x in actual if x not in expected]
    only_expected = [(x.get("file"), x.get("case")) for x in expected if x not in actual]
    assert actual == expected, (
        f"待补测清单与事实不一致（清单 {len(actual)} 条 vs 应登记 {len(expected)} 条）:\n"
        f"  只在清单里: {only_actual[:5]}\n"
        f"  只在事实里: {only_expected[:5]}"
    )

"""
================================================================
8-P 守卫: 界面不许许诺做不到的事
================================================================
本批 (2026-10-30) 修的核心缺陷 —— 界面**许诺**了它做不到的事:

  ① ⭐⭐⭐ 文档管理器的「文件夹权限分组」下拉**选了不起作用**
     (表格的 dataSource 根本不按 permGroup 过滤), 而那三个份数
     (IT 支持组 78 份 / 人力组 24 份 / 财务组 19 份) 是**写死的** ——
     后端既没有分组, 也没有"份数"这个概念。
     ⇒ 用户以为自己在缩小范围, 于是**漏看文档**。一个选了不起作用的筛选器
       比没有更糟。

  ② ⭐⭐⭐ 转人工卡片的「新建工单」按钮**没有 onClick 也没有 href**
     ⇒ 死按钮; 而后端 profile 的 next_steps 还承诺"或在【拓展】页新建工单",
       而那一页**只有「添加扩展源」** ⇒ 承诺链两处都断。

  ③ ⭐⭐ 「完成 / 失败」统计的窗口天数**写死三处**
     (SQL 的 timedelta(days=7) / 字段名 done_7d / 前端文案「7 日完成」),
     而**两个渲染点**(名册卡 / 办公室抽屉)各写了一份 ⇒ 改窗口只改得到一半,
     界面上会继续挂着 7 日而那个数其实是另一个窗口的。

  ④ ⭐⭐ 转人工的响应时限有**三份副本**(profile 的 next_steps 正文 /
     前端转人工卡片 / 后端不下发) ⇒ 改 profile 只会改到一半。

  ⑤ ⭐⭐ 审批待办数没有**口径**: approvalsTotal 是「status 这个集合的总数」,
     而界面把它标成「待批 N」 ⇒ 一旦有人 loadApprovals('approved'),
     界面上显示的就是**另一个集合**的数。(前端 vitest 层守)

  ⑥ ⭐⭐ 观测面板的快照写着**会腐化的实测数**
     (「后端全量 2717 passed」「变异验证 386 条」「意图准确率 91.7%」…)
     ⇒ 拿过期成绩当现状展示。

  ⑦ ⭐⭐ 通知 FAB 与通知抽屉在同一帧各调一次 loadApprovals()
     ⇒ 开一次抽屉打**两次** GET /api/approvals。(前端 vitest 层守)

  ⑧ ⭐ 「权限」段的两个开关是纯前端 state, 却**没挂演示档角标**
     (同文件另两段都挂了) ⇒ 界面把演示数据摆成了真实配置。

⭐ 本文件的判据一律**打效果**:
  · "窗口是不是真的下发了" —— 断言端点响应里有 window_days,
    不是断言"某个函数被调用过";
  · "界面是不是还在许诺" —— 断言**前端源码里没有那份写死的第二真相源**
    (跨源机械守卫, 剥注释后扫)。

⭐ 最后几组是**跨源**不变量 —— 它们的共同形状是:
  同一句话/同一个数字在两个地方各有一份, 改一处另一处不变。
  这类缺陷在单端单测里**永远看不见**, 只能靠"扫另一侧的源码"抓住。

每条用例都必须能变红 —— 见 backend/scripts/dev/verify_e2e_catches_regressions.py
的 [8-P] 条目。
================================================================
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tests import render_points as rp  # noqa: E402

REPO_DIR = Path(__file__).resolve().parents[2]
FRONTEND_SRC = REPO_DIR / "frontend" / "src"
BACKEND_APP = REPO_DIR / "backend" / "app"


# ============================================================
# 源码读取工具 (跨源守卫用)
# ============================================================
#
# ⭐⭐ 切片 1: 名册/办公室端点已停用 ⇒ 本文件**不再挂 HTTP 客户端**
#    (原先的 `client` / `admin_headers` 两个 fixture 已随之撤下,
#    统计类断言改为直接调统计函数 —— 见 TestEmployeeStatsCarryWindow)。

#: ⭐⭐ 2026-10-31 批次 8-Q: 剥注释与 JS 结构扫描**已收编**到 tests/render_points.py
#:   ——「同一规则的 N 个消费点 ⇒ 规则只写一处」。本文件只保留**独有**的判据,
#:   跨渲染点的族性质由 tests/test_render_point_consistency.py 统一施加。
_jsx_opening_tags = rp.jsx_opening_tags
_extract_js_block = rp.extract_js_block
_strip_py_comments = rp.strip_py_comments


def _frontend_source(rel: str) -> str:
    """读前端源文件并**剥掉注释** (实现收编在共享模块)。"""
    return rp.frontend_source(rel)


def _backend_source(rel: str) -> str:
    """读后端源文件并**剥掉注释**。"""
    path = BACKEND_APP / rel
    assert path.exists(), f"后端源文件不存在: {path}"
    return _strip_py_comments(path.read_text(encoding="utf-8"))


# ============================================================
# T1 名册统计: 窗口天数必须**随统计一起下发**
# ============================================================


class TestEmployeeStatsCarryWindow:
    """⭐ 窗口天数是后端的真相源, 前端据此渲染"N 日完成/失败"。

    少了 window_days, 前端只有两条路:
      · 写死 7 ⇒ 第二份真相源(改后端窗口只改得到一半);
      · 不显示 ⇒ 算得出来却不显示。
    两条都是"界面不许诺做不到的事"的变体。

    ⚠️⚠️ 切片 1: 名册(/api/employees)与办公室(/api/office)端点**已停用**
       (恒 503 + 迁移标记) ⇒ 本组**直接调统计函数**, 不走 HTTP:
         · `app.tasks.repo.employee_task_stats()` —— **主路径**(有任务时走它)
         · `app.api.tasks._office_stats()`           —— 办公室的统计入口
         · `app.api.tasks._empty_employee_stats()`   —— **兜底形状**
       语义一条没减: 窗口必须随统计**一起**下发, 且兜底与主路径形状一致。
    """

    def _seed_one_task(self, employee_id: str = "it_support") -> str:
        """造一条任务, 让统计走**主路径**(不是兜底)。"""
        from app.tasks import repo

        repo.ensure_schema()
        task_id = repo.create_task(
            title="8-P 探针任务",
            goal="",
            acceptance_criteria="",
            employee_id=employee_id,
            source="manual",
            created_by="u1",
        )
        assert task_id, "造不出任务 ⇒ 下面的断言会变成空跑"
        return task_id

    def test_t1_employee_stats_carry_window_days(self, tmp_db_path):
        """名册下发的每一份统计都必须带 window_days。"""
        from app.tasks import repo
        from app.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

        self._seed_one_task("it_support")
        self._seed_one_task("hr_assistant")

        stats = repo.employee_task_stats()
        assert stats, "统计是空的 —— 断言锚点错了(主路径根本没被执行过)"

        for emp, bucket in stats.items():
            assert "window_days" in bucket, (
                f"{emp} 的 stats 里没有 window_days ⇒ 前端只能写死窗口"
            )
            assert bucket["window_days"] == EMPLOYEE_STATS_WINDOW_DAYS, (
                f"{emp} 下发的窗口与后端常量不一致"
            )

        # ⭐ 兜底形状(没有任何任务的那位员工)同样必须带窗口 ——
        #   否则"没活干的员工"看起来是对的, "有活干的员工"却是错的。
        from app.api.tasks import _empty_employee_stats

        assert _empty_employee_stats()["window_days"] == EMPLOYEE_STATS_WINDOW_DAYS

    def test_t1_stats_from_real_tasks_carry_window_days(self, tmp_db_path):
        """⭐⭐⭐ **有任务时走的是 repo 主路径** —— 那条路径也必须带窗口。

        ⚠️⭐⭐ 这条是**补上**的, 而且补的缘由本身就是一次教训:
        首轮变异自证时, 把 `repo.py` 里的 `window_days` 改掉, 守卫**照样全绿**。
        ⇒ 根因: **空库**时名册对每个员工都走 `_empty_employee_stats()` 兜底
        ⇒ **repo 主路径根本没被执行过** ⇒ 守在兜底路径上的守卫打不到它。

        ⇒ 纪律: 「兜底路径正常」**不等于**「主路径正常」。
        凡是同一个值有**两条产出路径**的, 两条都得被断言,
        且主路径那条必须**先造出触发它的数据**。

        ⇒ 这里造一个任务, 让那位员工命中 repo 主路径, 再断言两个产出点
          (名册侧的 repo.employee_task_stats / 办公室侧的 _office_stats)。
        """
        from app.api.tasks import _office_stats
        from app.tasks import repo

        self._seed_one_task("it_support")

        stats = repo.employee_task_stats()
        bucket = stats.get("it_support")
        assert bucket is not None, "主路径没被命中 ⇒ 断言会变成空跑"
        assert (
            "window_days" in bucket
        ), (
            "有任务时走的是 repo 主路径, 而那条路径的统计里没有 window_days ⇒ "
            "前端对**有活干的员工**只能写死窗口(无活干的员工走兜底, 看起来是对的)"
        )
        assert bucket["window_days"] == repo.EMPLOYEE_STATS_WINDOW_DAYS

        # 同一个道理在办公室的统计入口上也成立 —— 它走的是同一个 repo 函数
        office_stats, available = _office_stats()
        assert available is True, "办公室统计取不到 ⇒ 前置条件不成立"
        office_bucket = office_stats.get("it_support")
        assert office_bucket is not None, "办公室没拿到这位员工的统计"
        assert (
            "window_days" in office_bucket
        ), "办公室的 repo 主路径同样没带 window_days ⇒ 抽屉只能写死窗口"
        assert office_bucket["window_days"] == repo.EMPLOYEE_STATS_WINDOW_DAYS

    def test_t1_office_stats_carry_window_days(self, tmp_db_path):
        """办公室下发的每一份统计也必须带 window_days。"""
        from app.api.tasks import _office_stats
        from app.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

        self._seed_one_task("it_support")
        self._seed_one_task("finance")

        stats_by_emp, available = _office_stats()
        assert available is True, "办公室统计取不到 ⇒ 断言锚点错了"
        assert stats_by_emp, "办公室统计是空的 —— 断言锚点错了"

        for emp, bucket in stats_by_emp.items():
            assert "window_days" in bucket, (
                f"{emp} 的 stats 里没有 window_days ⇒ 抽屉只能写死窗口"
            )
            assert bucket["window_days"] == EMPLOYEE_STATS_WINDOW_DAYS

    def test_t1_empty_stats_shape_matches_repo_shape(self, tmp_db_path):
        """⭐⭐ 兜底形状与 repo 下发的形状必须**逐字一致**。

        为什么要单独守: 兜底 stats 在 api/tasks.py 里手写了一遍字面量,
        repo 的真形状在 repo.py 里 —— 两份 ⇒ 改一边另一边不变 ⇒
        "同一个数在两个端点读到的字段集不同"。

        ⚠️ 切片 1: 这里直接比两个**统计函数**的形状(不再走 HTTP 端点)。
        """
        from app.api.tasks import _empty_employee_stats
        from app.tasks import repo

        self._seed_one_task("it_support")

        repo_bucket = repo.employee_task_stats().get("it_support")
        assert repo_bucket is not None, "主路径没被命中 ⇒ 断言会变成空跑"

        empty = _empty_employee_stats()
        assert set(empty.keys()) == set(repo_bucket.keys()), (
            f"兜底 stats 形状与 repo 的真形状不一致: "
            f"{sorted(empty.keys())} vs {sorted(repo_bucket.keys())}"
        )
        assert set(empty.keys()) == {
            "active",
            "done_7d",
            "failed_7d",
            "window_days",
        }, f"兜底 stats 形状变了: {sorted(empty.keys())}"

    def test_t1_window_constant_matches_field_names(self):
        """⭐⭐⭐ 机械守卫: 窗口常量与字段名里嵌的那个数字必须一致。

        为什么需要它: 字段名 `done_7d` / `failed_7d` 是**已发布的 API 契约**
        (改名会波及一批既有守卫), 但名字里嵌着窗口天数 ⇒ 改常量不改名字,
        字段名就在撒谎 —— "done_7d" 里装的是 30 天的数。

        ⇒ 这条守卫把"常量改了名字没改"变成**红的**。
        """
        from app.tasks.repo import EMPLOYEE_STATS_WINDOW_DAYS

        src = _backend_source("tasks/repo.py")
        # 只认**代码**里的字段名(SQL 别名与 dict 键), 不认注释。
        found = {int(n) for n in re.findall(r"\b(?:done|failed)_(\d+)d\b", src)}
        assert found, (
            "repo.py 里没找到 done_Nd / failed_Nd 字段名 —— "
            "字段名改了的话, 这条守卫要跟着改(而不是变成永远绿)"
        )
        assert found == {EMPLOYEE_STATS_WINDOW_DAYS}, (
            f"字段名里的窗口 {sorted(found)} 与常量 {EMPLOYEE_STATS_WINDOW_DAYS} 不一致 ⇒ "
            "字段名在说谎(比如 done_7d 里装的是另一个窗口的数)"
        )


# ============================================================
# T2 转人工: 响应时限必须由后端单点下发, 且不得承诺不存在的入口
# ============================================================


class TestTransferPromise:
    """⭐ 转人工卡片上的每句话都必须**后端真的承诺过**。

    切片 1 迁移说明 (2026-12-06):
      真相源从 `app/domain/profiles/it_support.py::TRANSFER_SPEC` 换成
      **领域包**的 `pack.safety.transfer`（`app/packs/models.py::TransferSpec`）。

      ⭐ 口径的关键变化: 旧 profile 有 `sla_text`（响应时限），
        新包**没有**这个字段 —— 包没声明响应时限 ⇒ 后端**不下发** ⇒
        界面拿不到就不显示那一句（`app/api/chat.py::_transfer_payload` 注释：
        「领域包没有声明响应时限 ⇒ 界面不许许诺包没承诺的东西」）。
        ⇒ 「不许许诺」的实现方式从"下发一份真话"变成"**不下发**"。
      旧 profile 的 `next_steps` 换成了包的 `handoff_text`（转人工时对外说的那段话）。
    """

    @staticmethod
    def _transfer_spec():
        from app.packs.runtime import get_active_pack

        return get_active_pack().safety.transfer

    def test_t2_transfer_payload_carries_hotline_and_hours(self):
        """transfer 事件的负载必须带**包声明的**热线与工时。"""
        from app.api.chat import _transfer_payload

        transfer = self._transfer_spec()
        payload = _transfer_payload(reason="探针")
        assert payload["type"] == "transfer"
        assert payload["hotline"] == transfer.hotline, (
            "下发的热线与包声明的不一致 —— 界面显示的是后端没承诺的那句"
        )
        assert payload["hours"] == transfer.hours, (
            "下发的工时与包声明的不一致"
        )

    def test_t2_transfer_payload_does_not_invent_an_sla(self):
        """⭐⭐ 包没声明响应时限 ⇒ 后端**不许**下发时限。

        界面拿不到就不显示那一句 —— 这是"界面不许诺做不到的事"的
        **正向形态**：与其下发一个谁都没承诺过的数字，不如不下发。
        """
        from app.api.chat import _transfer_payload

        payload = _transfer_payload(reason="探针")
        assert "sla_text" not in payload, (
            "transfer 事件下发了 sla_text —— 包并没有声明响应时限, "
            "界面会显示一句后端从没承诺过的话"
        )

    def test_t2_transfer_event_has_single_production_point(self):
        """⭐ `"type": "transfer"` 在 chat.py 里**只允许有一处**。

        为什么: 转移事件有两个产出路径(用户主动要人工 / safety 触发),
        此前它们共用 _transfer_payload —— 一旦有人新写一处 dict,
        那个新起点就**不会**带 hotline/hours ⇒ 界面在某些路径上又变回写死。
        ⇒ 数量 > 1 就是"某条路径漏了字段"的信号。
        """
        src = _backend_source("api/chat.py")
        hits = re.findall(r'"type"\s*:\s*"transfer"', src)
        assert len(hits) == 1, (
            f"chat.py 里 \"type\": \"transfer\" 出现了 {len(hits)} 处 ⇒ "
            "有转移事件不走 _transfer_payload ⇒ 那条路径不会带 hotline/hours"
        )

    def test_t2_pack_declares_hotline_and_hours(self):
        """包必须**声明**热线与工时 —— 空串 = 后端没承诺, 界面就该不显示。"""
        transfer = self._transfer_spec()

        assert transfer.hotline.strip(), (
            "包没声明 hotline ⇒ 界面不该显示任何热线(空串是对的, 但要有人守)"
        )
        assert transfer.hours.strip(), (
            "包没声明 hours ⇒ 界面不该显示任何工时"
        )
        assert transfer.groups, "包没声明受理组 ⇒ 转人工卡片无处可指"

    def test_t2_handoff_text_promises_nothing_false(self):
        """⭐⭐⭐ 转人工文案不得承诺**界面上不存在的入口**。

        旧 profile 的 next_steps 写着"或在【拓展】页新建工单", 而那一页
        只有「添加扩展源」—— 承诺链是断的: 用户照着做, 找不到那个入口。
        """
        text = self._transfer_spec().handoff_text

        assert text.strip(), "转人工文案是空的 —— 用户看不到任何交代"
        assert "新建工单" not in text, (
            "转人工文案承诺了「新建工单」, 而界面上没有那个入口 ⇒ 承诺链是断的"
        )
        assert "拓展" not in text, (
            "转人工文案提到了【拓展】页, 而那一页没有新建工单入口 ⇒ 承诺链是断的"
        )

    def test_t2_handoff_text_is_actionable_without_missing_ui(self):
        """⭐ 转人工文案给出的每一步都必须**真的可执行**。

        判据: 文案里提到的**号码/动作**要么是包自己的字段(hotline),
        要么是"在对话里补充信息"这种不依赖任何界面的动作。
        ⇒ 换句话说: 不许出现"到某个页面点某个按钮"这种依赖缺失入口的指令。
        """
        transfer = self._transfer_spec()

        assert transfer.hotline in transfer.handoff_text, (
            "转人工文案没提热线 —— 那是这一步唯一的可执行动作"
        )


# ============================================================
# T3 跨源机械守卫: 前端不许再写一份后端已经下发的真相
# ============================================================


class TestFrontendHasNoSecondSourceOfTruth:
    """⭐⭐⭐ 这一组的形状是"同一句话在两个地方各有一份"。

    单端单测永远看不见它们: 后端改了, 前端那份还在, 两边各自都对。
    ⇒ 只能靠"扫另一侧的源码"抓住。

    ⚠️ 全部**剥注释后**再扫 —— 每一处修好的地方都在注释里写着
    "此前这里写死了 7 日", 不剥就会全部假红。
    """

    # ⭐⭐⭐ 2026-10-31 批次 8-Q: 下面这四条跨源判据已**上收为族性质**
    #   (收编在 tests/render_points.py, 由 tests/test_render_point_consistency.py
    #    对**推导出来的每一个渲染点**统一施加):
    #     · 名册统计窗口读 window_days / 不许写死窗口 → 族 `employee_stats`
    #     · 转人工时限读 slaText / 不许写死时限 → 族 `transfer`
    #     · 转人工卡片不许有死按钮 → 族 `transfer`
    #     · 文档管理器不许有假分组筛选 / 不许写死份数 → 族 `documents`
    #   ⭐ 为什么上收: 旧写法是**手写渲染点清单**(只钉住已知的两三个),
    #     而 8-Q 查出的活缺陷恰恰发生在"清单里没写"的渲染点上 ——
    #     8-P 自己写的 `test_t3_roster_render_points_use_backend_window`
    #     就是一份手写清单(两个文件), 第三个渲染点出现时它不会红。
    #     ⇒ 改成族性质后: 渲染点由源码**推导** ⇒ 新增渲染点自动被扫。

    def test_t3_document_manager_states_the_truth(self):
        """文档管理器必须**如实说明**它做不到什么。

        正向断言: 那句诚实说明在。负向断言(上面那条)只保证"没有假话",
        不保证"说了实话" —— 一个什么都不写的界面同样满足负向断言。

        ⭐ 这条是**单点**断言(只有这一个组件该写这句话)⇒ 留在本文件;
          它的路径也收编在共享模块 (rp.PATHS) 里, 免得散落。
        """
        src = _frontend_source(rp.PATHS["document_manager"])
        assert "后端暂无分组能力" in src, (
            "文档管理器没有如实说明「后端暂无分组能力」⇒ "
            "界面既没说真话, 也没说假话 —— 用户仍然不知道能不能按分组看"
        )

    # ⭐⭐⭐ 2026-10-31 批次 8-Q: 「观测面板快照不许有会腐化的实测数」已**上收**
    #   为族性质 `observability_snapshot` (收编在 tests/render_points.py)。
    #   旧写法只盯这一个文件的两个常量 ⇒ 新增第二个快照渲染点时它不会红;
    #   族性质则由源码**推导**渲染点 ⇒ 新增即被扫。


# ============================================================
# 小工具
# ============================================================
#
# ⭐⭐⭐ 2026-10-31 批次 8-Q: `_jsx_opening_tags` / `_extract_js_block` /
#   `_strip_js_comments` **已收编**到 tests/render_points.py(共享模块)。
#   ⇒ 「同一规则的 N 个消费点 ⇒ 规则只写一处」: 8-P 的这条跨源判据与
#     8-Q 的族性质用的是**同一套扫描实现**, 不会各自漂移。
#   ⇒ 本文件顶部已把它们**别名**过来, 保持既有调用点不变。

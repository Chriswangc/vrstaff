"""
================================================================
test_number_truth_source.py — 界面上的数字必须是真的 (批次 8-U)
================================================================
对应实现:
  - app/tasks/repo.py::employee_status_counts / count_tasks
  - app/tasks/office.py::derive_work_state / derive_work_state_from_counts
  - app/api/tasks.py::list_employees / list_office / office_employee_detail
  - app/kg/queries.py::get_node_detail

⭐⭐⭐ 本文件守的是什么:
   **界面上的每个数字都必须指向一个后端算出来的真值**, 而不是
   "这一页有几条" 拿来当总数。8-U 实测到 5 条真缺陷, 全是同一个形状:

     ① 办公室抽屉标题写「任务 (20)」 —— 那个 20 是 recent_tasks 这一**页**
        的长度; 这位员工其实有 137 条任务。
     ② 「正在执行任务」把**等审批**的人算成在忙 —— 名册口径是
        "有没有非终态任务"(含 WAITING_APPROVAL), 办公室口径把等审批单列
        ⇒ 同一个人, 两处互相打架, 两处都在说谎。
     ③ 图谱抽屉「关联节点 (50)」 —— 那个 50 是 LIMIT 50 的**截顶**。
     ④ active_task_count 被 limit 封顶 ⇒ 数据量一涨, 数字就永久停在上限。
     ⑤ 编排页标题写死「真实 22 节点快照 · 7 岗位 / 任务 9 态状态机」
        —— 拓扑或状态机一改, 界面就在说一件**已经不成立**的事。

⭐ 断言纪律:
   · 断言**效果**("这个数等于后端算出的真值"), 不是"源码里出现了某个字面量"。
   · 跨端点对账用**两个独立来源**(名册端点 vs 办公室端点)—— 这两个端点
     是各自独立读库的, 对上账才有意义; 拿同一个函数的两份输出自比是空转。
   · 计数类断言必须**造得够多**才能顶穿 limit:
     详情页的 recent_tasks limit=20 / active_tasks limit=50 ⇒ 造 60 条。
   · **正对照必须有**: 没有任务的员工必须落在 idle(而不是 unknown),
     否则"永远返回 unknown"的实现也能让所有"不是 running"的断言全绿。

⭐⭐ 切片 1 的改写（端点已停用 ⇒ 不走 HTTP）
--------------------------------------------------
名册(/api/employees)与办公室(/api/office)端点现在恒 503
⇒ 这里**直接调端点函数**(`app.api.tasks.list_employees` /
`list_office` / `office_employee_detail`)与**数据层**计数函数
(`app.tasks.repo.count_tasks` / `employee_status_counts`)。
语义一条没减, 只是不再经过路由层 —— 切片 2/3 恢复端点时这些断言
必须原样转绿。

⭐⭐⭐ 切片 1 的改写之二（名册由**领域包**派生 ⇒ 员工 id 必须从包里取）
----------------------------------------------------------------------
切片 1 之后名册的唯一真相源是 `packs/<id>/pack.yaml` 的 `employees:`
（`app/packs/employees.py::load_employees` 做只读派生）, 当前包只声明
**两个岗位**（`it_support` / `hr_assistant`）。

⇒ 本文件原来写死的 `finance` / `sales` / `ops` / `researcher`
   **在名册里查不到人** ⇒ `list_employees` 抛 KeyError /
   `office_employee_detail` 抛 404。

⚠️⚠️ 改写的**纪律**（不许掏空守卫）:
  · 断言对象改成**从包里派生的真实名册员工**（`_pack_employee_ids`）,
    不是"断言查不到就是对的", 也不是 `pytest.skip`;
  · 承重墙语义一条没减: 跨端点对账 / 等审批不算执行 /
    真空闲落 idle（正对照）/ legacy status 字段 / 真总数 vs 页长 /
    概览与详情一致;
  · 负载场景按**时间线**分步铺开（包只有两个岗位 ⇒ 没法让四个人
    同时各占一种负载, 但可以把同一个人的负载依次推过
    queued → running → awaiting_approval, 让另一个人保持 idle）。
================================================================
"""

from unittest.mock import MagicMock, patch

import pytest

# ============================================================
# 夹具
# ============================================================
#
# ⚠️⚠️ 切片 1: 名册(/api/employees)与办公室(/api/office)端点**已停用**
#   (恒 503 + 迁移标记, 见 app/api/migration.py) ⇒ 本文件**不再经过 HTTP**。
#
#   ⇒ 做法: **直接调端点函数**(`app.api.tasks.list_employees` /
#     `list_office` / `office_employee_detail`)。它们是**普通同步函数**
#     (FastAPI 的 `@router.get` 只是登记, 返回的还是原函数), 且 body 里
#     **不使用** `user` 参数 ⇒ 直接调用得到的就是端点真正会返回的那份数据。
#
#   ⇒ 为什么不是"把守卫删了": 这个文件守的是**活着的**语义 ——
#     名册与办公室对"这个人现在在干什么"必须给出同一个答案,
#     总数必须是真总数而不是"这一页有几条"。
#     那两条语义在切片 2/3 恢复端点时**一条都不能少**, 所以守卫改成
#     "直接调函数"而不是删掉。
# ============================================================


def _repo():
    """⚠️ **每次调用都重新 import** —— conftest 每个测试前后清 sys.modules,
    顶层 import 会拿到**收集期**那个实例, 它绑定的不是当前这批 config
    ⇒ 测试数据会写进生产库(仓库里有这个事故的记录)。"""
    from app.tasks import repo

    return repo


@pytest.fixture
def db(tmp_db_path):
    """只要隔离库就位(不挂 HTTP 客户端)。"""
    return tmp_db_path


def _make_task(employee_id: str, title: str = "任务") -> str:
    repo = _repo()
    repo.ensure_schema()
    return repo.create_task(
        title=title,
        goal="",
        acceptance_criteria="",
        employee_id=employee_id,
        source="manual",
        created_by="u1",
    )


def _advance(task_id: str, *path: str) -> None:
    """沿**合法**路径推进状态(非法迁移会抛 ValueError —— 那正是我们要的纪律)。"""
    repo = _repo()
    current = "PENDING"
    for nxt in path:
        assert repo.compare_and_set_status(task_id, from_status=current, to_status=nxt)
        current = nxt


#: 推进到目标状态的合法路径(状态机穷尽转移表)。
_PATHS = {
    "PENDING": (),
    "PLANNING": ("PLANNING",),
    "PLANNED": ("PLANNING", "PLANNED"),
    "EXECUTING": ("PLANNING", "PLANNED", "EXECUTING"),
    "WAITING_APPROVAL": ("PLANNING", "PLANNED", "EXECUTING", "WAITING_APPROVAL"),
}


def _make_task_in_state(employee_id: str, status: str) -> str:
    tid = _make_task(employee_id, title=f"任务-{status}")
    _advance(tid, *_PATHS[status])
    return tid


def _roster_map() -> dict[str, dict]:
    """名册视图 —— **直接调端点函数**(不走 HTTP; 端点已停用)。"""
    from app.api.tasks import list_employees

    body = list_employees(user=None)
    return {e["employee_id"]: e for e in body["employees"]}


def _office_map() -> dict[str, dict]:
    """办公室概览 —— **直接调端点函数**(不走 HTTP; 端点已停用)。"""
    from app.api.tasks import list_office

    body = list_office(user=None)
    return {e["employee_id"]: e for e in body["employees"]}


def _office_detail(employee_id: str) -> dict:
    """办公室详情 —— **直接调端点函数**(不走 HTTP; 端点已停用)。"""
    from app.api.tasks import office_employee_detail

    return office_employee_detail(employee_id=employee_id, user=None)


def _pack_employee_ids() -> list[str]:
    """当前**领域包**声明的岗位 id（名册由包派生 ⇒ 真相源是包，不是测试里的字面量）。

    ⭐⭐ 为什么必须从包里取, 而不是把 `it_support` / `hr_assistant` 写死:
      切片 1 之后名册**只有两个岗位**（包声明什么就有什么）⇒ 用例里写死的
      旧员工 id（`finance` / `sales` / `ops` / `researcher`）**查不到人**
      ⇒ 名册端点 KeyError / 办公室详情 404。
      ⇒ 但也不能反过来"断言查不到就是对的" —— 那等于把守卫掏空。
      ⇒ 正确姿势: **从包派生真实存在的名册员工**, 再对它断言。

    ⚠️ 至少要两个岗位: 这批守卫要表达"一个在忙 / 一个空闲"这种**对照**,
      只有一个岗位就没法造出对照 ⇒ 直接失败(而不是悄悄跳过)。
    """
    from app.packs.employees import load_employees

    ids = sorted(load_employees())
    assert len(ids) >= 2, (
        f"当前领域包只声明了 {len(ids)} 个岗位 {ids} ⇒ 造不出"
        "「一个在忙、一个空闲」的对照 ⇒ 这批守卫的前提不成立"
    )
    return ids


# ============================================================
# 一、名册 ↔ 办公室: 对"这个人现在在干什么"必须给出同一个答案
# ============================================================


def _assert_roster_office_agree(expected: dict[str, str]) -> None:
    """名册与办公室对**每个**人的工作态必须一致, 且与期望一致。

    ⭐ 两个端点是**各自独立读库**的 ⇒ 对上账才有意义。
    ⭐⭐ 断言的是**效果**（两个端点给出同一个答案）, 不是源码里有没有某个字面量。
    """
    roster = _roster_map()
    office = _office_map()

    for emp, want in expected.items():
        assert emp in roster, f"名册里没有 {emp} ⇒ 前置条件不成立"
        assert emp in office, f"办公室里没有 {emp} ⇒ 前置条件不成立"
        assert roster[emp].get("work_state") == want, (
            f"名册说 {emp} 是 {roster[emp].get('work_state')!r}, 期望 {want!r}"
        )
        assert office[emp].get("work_state") == want, (
            f"办公室说 {emp} 是 {office[emp].get('work_state')!r}, 期望 {want!r}"
        )
        # ⭐⭐ 对账: 两个**独立**来源必须一致
        assert roster[emp].get("work_state") == office[emp].get("work_state"), (
            f"名册说 {emp} 是 {roster[emp].get('work_state')!r}, "
            f"办公室说是 {office[emp].get('work_state')!r} ⇒ 口径分裂"
        )


def test_roster_and_office_agree_on_work_state_for_every_kind_of_load(db):
    """⭐⭐⭐ 名册与办公室讲的是**同一件事**, 必须对账。

    8-U 实测的口径分裂:
      · 名册  = "有没有**非终态**任务" ⇒ WAITING_APPROVAL 满足 ⇒ 等审批的人
        被算成"在忙";
      · 办公室 = 把等审批**单列**成一态 ⇒ 同一个人, 办公室写着「等审批」,
        通知抽屉写着「N 名员工正在执行任务」⇒ 两处都在说谎。

    ⇒ 修法不是"两边各改一句文案", 是让两边**喂同一个判据**。
      这条守卫钉的是**对账结果**: 四种负载(排队/执行中/等审批/空闲),
      两端点必须一致。

    ⚠️ 两个端点是**各自独立读库**的 ⇒ 对上账才有意义。
    ⚠️ 切片 1: 两个端点已停用 ⇒ 这里**直接调端点函数**(不走 HTTP)。

    ⭐⭐ 切片 1 改写: 名册由**领域包**派生 ⇒ 只有包声明的岗位真实存在。
      ⇒ 用例里的员工 id 改成**从包里取**（`_pack_employee_ids`）, 不再写死
        已不存在的 `finance` / `ops` / `researcher`。
      ⇒ 负载按**时间线**逐步铺开（一个场景一步, 每步都重新读库对账）:
        包只有两个岗位 ⇒ 没法让四个人同时各占一种负载, 但可以**分步**把
        同一个人的负载依次推到 queued → running → awaiting_approval,
        并让另一个人保持 idle ⇒ 四种负载**一条不少**地被对账过。
    """
    a, b = _pack_employee_ids()[:2]

    # 场景 ①: a 有一条待跑任务 ⇒ queued; b 一个任务都没有 ⇒ idle
    _make_task_in_state(a, "PENDING")
    _assert_roster_office_agree({a: "queued", b: "idle"})

    # 场景 ②: b 开始执行 ⇒ running; a 仍在排队
    _make_task_in_state(b, "EXECUTING")
    _assert_roster_office_agree({a: "queued", b: "running"})

    # 场景 ③: a 的任务卡进审批闸 ⇒ awaiting_approval(优先级高于 queued);
    #          b 仍在执行
    _make_task_in_state(a, "WAITING_APPROVAL")
    _assert_roster_office_agree({a: "awaiting_approval", b: "running"})


def test_roster_work_state_is_not_running_when_only_waiting_approval(db):
    """⭐⭐ 等审批的人**不是**"正在执行任务" —— 名册与办公室都必须这么判。

    这条钉的是 8-U 的核心修复点: 名册原先只有 busy/idle 二值, 而 busy 的
    判据("有没有非终态任务")把 WAITING_APPROVAL 也算进去 ⇒ 一个**卡在审批
    闸上**的人被说成"在忙"。

    ⚠️ 正对照在下一条(真空闲 ⇒ idle), 否则"永远返回 idle/unknown"的实现
    也能让这条绿。
    """
    a, b = _pack_employee_ids()[:2]

    _make_task_in_state(a, "WAITING_APPROVAL")

    roster = _roster_map()
    office = _office_map()

    assert roster[a].get("work_state") == "awaiting_approval"
    assert office[a].get("work_state") == "awaiting_approval"
    assert roster[a].get("work_state") != "running", (
        "只有等审批任务的人被算成 running ⇒ 等审批被说成了在执行"
    )
    # ⭐⭐ 正对照: 另一个人**一个任务都没有** ⇒ 必须落 idle(不是 unknown),
    #   否则"永远返回 unknown"也能让上面两条断言全绿。
    assert roster[b].get("work_state") == "idle", (
        f"没任务的人被说成 {roster[b].get('work_state')!r} ⇒ "
        "『算出来是空闲』与『算不出来』被混成了一件事"
    )
    assert office[b].get("work_state") == "idle"


def test_roster_work_state_is_idle_when_no_tasks_at_all(db):
    """⭐⭐ 正对照: 真的没活 ⇒ idle(不是 unknown)。

    "算出来是空闲"与"算不出来"必须可区分(office.py 的核心纪律);
    但反过来也不许把"真的空闲"说成"未知" —— 那会让界面永远在喊故障。
    """
    a, b = _pack_employee_ids()[:2]

    roster = _roster_map()
    office = _office_map()

    for emp in (a, b):
        assert roster[emp].get("work_state") == "idle", (
            f"名册说没任务的 {emp} 是 {roster[emp].get('work_state')!r} ⇒ "
            "『真的空闲』被说成了『未知』"
        )
        assert office[emp].get("work_state") == "idle", (
            f"办公室说没任务的 {emp} 是 {office[emp].get('work_state')!r}"
        )


def test_roster_work_state_is_unknown_when_the_judgement_is_unavailable(db, monkeypatch):
    """⭐⭐⭐ 判据取不到 ⇒ 名册必须说 **unknown**, 不许说 idle。

    "算不出来"与"算出来是空闲"必须可区分(office.py 的核心纪律)。
    名册这条是 8-U 新加的字段 ⇒ 它也得守同款纪律:
    一条数据库故障不该被读成"全员没干活"。

    ⚠️ 这里打的是**统计查询**这一个口子 —— 名册请求本身仍然成功
      (所以不是 500), 只是"忙闲判据"不可信 ⇒ 恰恰是最容易被悄悄
      落回 idle 的那种降级。
    """
    repo = _repo()

    def _boom() -> dict[str, dict[str, int]]:
        raise RuntimeError("模拟 SQLite 故障")

    monkeypatch.setattr(repo, "employee_status_counts", _boom)

    roster = _roster_map()
    assert roster, "名册请求本身应该成功 ⇒ 前置条件不成立"
    for emp, item in roster.items():
        assert item.get("work_state") == "unknown", (
            f"判据取不到时名册说 {emp} 是 {item.get('work_state')!r} ⇒ "
            "『算不出来』被说成了『空闲』"
        )


def test_roster_keeps_legacy_status_field_for_backward_compat(db):
    """⭐ 名册的**旧** `status`(busy/idle) 必须保留 —— 前端与外部契约都还在用。

    8-U 的做法是**加**一个精确口径的 `work_state`, 不是**替换**旧字段
    (替换会打断既有守卫与外部调用方)。

    ⚠️ 顺带钉住旧口径与新口径的**已知差异**: 只有等审批任务时, 旧字段
    仍是 busy(它数的是"有没有非终态任务"), 而 work_state 是
    awaiting_approval ⇒ 两者**不是**同一个口径, 前端消费点必须用后者。
    这条断言是为了让"有人把 busy 换成 awaiting_approval"时立刻红 ——
    那会**打断既有契约**, 而不是修好口径分裂。
    """
    a, _ = _pack_employee_ids()[:2]

    _make_task_in_state(a, "WAITING_APPROVAL")

    roster = _roster_map()
    assert roster[a].get("status") == "busy", (
        "旧字段 status 被改掉了 ⇒ 既有契约被打断(8-U 是加字段, 不是换字段)"
    )
    assert roster[a].get("work_state") == "awaiting_approval"


# ============================================================
# 二、计数不许被 limit 封顶 (P1: 抽屉里的「任务 (20)」)
# ============================================================
#
# ⚠️ 切片 1: 办公室端点已停用 ⇒ 这里**直接调端点函数** + **直接调数据层**
#    (repo.count_tasks / repo.employee_status_counts), 不走 HTTP。
#    断言仍然是"真总数 vs 页长"这条语义, 一条没丢。
# ============================================================


def test_office_detail_task_total_is_the_true_total_not_the_page_length(db):
    """⭐⭐⭐ 抽屉标题里的 N 必须是**真总数**, 不是"这一页有几条"。

    8-U 实测: 详情端点 recent_tasks 的 limit 是 20, 而界面标题写的是
    `recent_tasks.length` ⇒ 标题「任务 (20)」在真实数据里是**一句假话**
    (那位员工有 137 条)。

    ⇒ 造 60 条 ⇒ 真总数 60, 这一页 20 ⇒ 两个数必须**分开说**。

    ⭐ 切片 1 改写: 员工 id 取**包派生**的真实名册员工（详情端点对
      不存在的员工直接 404 ⇒ 断言对象必须是真实存在的名册员工）。
    """
    a, _ = _pack_employee_ids()[:2]

    for i in range(60):
        _make_task(a, title=f"批量任务-{i}")

    body = _office_detail(a)

    assert len(body["recent_tasks"]) == 20, (
        f"这一页应该是 20 条, 实际 {len(body['recent_tasks'])} ⇒ 夹具/limit 变了"
    )
    assert body.get("task_total") == 60, (
        f"task_total 必须是真总数 60, 实际 {body.get('task_total')!r} "
        "⇒ 它取的是这一页的长度, 不是真值"
    )
    assert body.get("task_total") != len(body["recent_tasks"]), (
        "task_total 与页长相等 ⇒ 造数不够, 顶不穿 limit, 断言空转"
    )

    # ⭐ 数据层: 真总数由 repo.count_tasks 单独算, 不受 limit 影响。
    repo = _repo()
    assert repo.count_tasks(employee_id=a) == 60
    assert len(repo.list_tasks_by_employee(a, limit=20)) == 20


def test_office_detail_active_task_count_is_aggregate_not_page_length(db):
    """⭐⭐⭐ active_task_count 必须来自**聚合计数**, 不受 limit=50 影响。

    详情端点取任务行时 limit=50 ⇒ 60 条非终态任务时, 旧实现给 50。
    ⇒ 这条用 60 条把上限顶穿。

    ⭐ 为什么必须是"聚合计数"而不是"再多查一次":
       repo.employee_status_counts() 是一条 GROUP BY 聚合, 不受 limit 影响,
       且名册与办公室**共用**这一份 ⇒ 两个端点的忙闲必然一致(上一节)。

    ⭐ 切片 1 改写: 员工 id 取**包派生**的真实名册员工。
    """
    a, _ = _pack_employee_ids()[:2]

    for i in range(60):
        _make_task(a, title=f"批量任务-{i}")

    body = _office_detail(a)

    assert len(body["active_tasks"]) == 50, (
        f"这一页应该是 50 条, 实际 {len(body['active_tasks'])} ⇒ 夹具/limit 变了"
    )
    assert body.get("active_task_count") == 60, (
        f"active_task_count 必须是聚合计数 60, 实际 {body.get('active_task_count')!r} "
        "⇒ 它被 limit 封顶了"
    )

    # ⭐ 数据层: 聚合真值不被 limit 截顶。
    repo = _repo()
    bucket = repo.employee_status_counts().get(a, {})
    assert sum(bucket.values()) == 60
    assert len(repo.list_active_tasks(employee_id=a, limit=50)) == 50


def test_office_overview_active_task_count_matches_detail(db):
    """⭐⭐ 概览与详情对**同一个人**必须给出同一个 active_task_count。

    两条路径各自读库, 数字却必须一致 —— 否则两个页面在讲两个版本的事实。

    ⭐ 切片 1 改写: 员工 id 取**包派生**的真实名册员工（详情端点对
      不存在的员工直接 404 ⇒ 断言对象必须是真实存在的名册员工）。
    """
    _, b = _pack_employee_ids()[:2]

    for i in range(60):
        _make_task(b, title=f"批量任务-{i}")

    overview = _office_map()
    detail = _office_detail(b)

    assert overview[b].get("active_task_count") == 60
    assert detail.get("active_task_count") == 60
    assert overview[b].get("active_task_count") == detail.get("active_task_count")


def test_employee_status_counts_excludes_terminal_and_is_not_capped():
    """⭐⭐⭐ 聚合真值本身: 只含**非终态**, 且**不被 limit 封顶**。

    ① 含终态 ⇒ 名册会把"已完成"的人算成在忙(旧口径的病根之一);
    ② 受 limit 影响 ⇒ 数据量一涨, 有人被判成空闲。

    ⭐ 切片 1 改写: 员工 id 取**包派生**的真实名册员工（旧写法里的
      `researcher` 已不在包声明里 ⇒ 断言落在一个不存在的人身上）。
    """
    repo = _repo()
    repo.ensure_schema()

    a, _ = _pack_employee_ids()[:2]

    for i in range(60):
        tid = _make_task(a, title=f"待跑-{i}")
        del tid

    done = _make_task(a, title="已完")
    _advance(done, "PLANNING", "PLANNED", "EXECUTING", "VERIFYING", "DONE")

    counts = repo.employee_status_counts()
    bucket = counts.get(a, {})

    assert bucket.get("PENDING") == 60, (
        f"60 条待跑任务必须被数到, 实际 {bucket.get('PENDING')!r} ⇒ 聚合计数被封顶了"
    )
    assert "DONE" not in bucket, (
        f"终态不得参与忙闲判定, 实际 bucket={bucket!r}"
    )
    assert sum(bucket.values()) == 60, f"聚合里混进了别的东西: {bucket!r}"


# ============================================================
# 三、两个入口共用同一套判据 (规则只写一处)
# ============================================================


@pytest.mark.parametrize(
    "statuses",
    [
        [],
        ["PENDING"],
        ["PENDING", "PENDING"],
        ["EXECUTING"],
        ["EXECUTING", "WAITING_APPROVAL"],
        ["WAITING_APPROVAL", "WAITING_APPROVAL"],
        ["PLANNED", "PENDING"],
        ["EXECUTING", "PLANNED", "WAITING_APPROVAL"],
        ["DONE", "EXECUTING"],
        ["DONE", "FAILED", "CANCELLED"],
    ],
)
def test_derive_work_state_from_counts_matches_task_row_entry(statuses):
    """⭐⭐⭐ 聚合入口与任务行入口必须给出**同一个答案**。

    ⭐ 为什么这条重要: 名册拿不到任务**行**(只有聚合计数), 办公室拿得到
      行。若两个入口各写一套推导, 同一个人的答案就会分叉 —— 这正是 8-U
      修掉的那个缺陷, 而它**曾经没有任何守卫**(全族无守卫)。

    ⇒ 这条钉住"判据只有一份"(office.py::_classify_status / _state_from_groups)。
    """
    from app.tasks.office import derive_work_state, derive_work_state_from_counts

    rows = [{"status": s} for s in statuses]
    counts: dict[str, int] = {}
    for s in statuses:
        counts[s] = counts.get(s, 0) + 1

    assert derive_work_state_from_counts(counts) == derive_work_state(rows), (
        f"两个入口对 {statuses!r} 给出不同答案 ⇒ 判据有两份"
    )


def test_derive_work_state_from_counts_counts_waiting_approval_by_amount():
    """⭐⭐ waiting_approval_count 是**独立计数**, 按**条数**算, 不是按"有没有"。

    一个员工可能同时有一个任务在执行、另一个卡在等人批 ⇒ 两个事实都要留。
    """
    from app.tasks.office import derive_work_state_from_counts

    state, waiting = derive_work_state_from_counts({"WAITING_APPROVAL": 3})
    assert state == "awaiting_approval"
    assert waiting == 3, f"waiting 必须是条数 3, 实际 {waiting!r}"


# ============================================================
# 四、图谱: 关联节点的真总数 + 可见性口径必须与主图谱一致
# ============================================================


def _mock_neo4j(queries, *, neighbors, total):
    """把 get_node_detail 的三次 session.run 依次喂好。"""
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess

    node_run = MagicMock()
    node_run.single.return_value = {
        "n": {"name": "支付网关"},
        "labels": ["Product"],
        "doc_id": None,
        "source_doc_ids": None,
        "read_deny_user": None,
    }
    nb_run = MagicMock()
    nb_run.__iter__.side_effect = lambda: iter(neighbors)
    cnt_run = MagicMock()
    cnt_run.single.return_value = {"total": total}

    sess.run.side_effect = [node_run, nb_run, cnt_run]
    return mock_driver, sess


def test_graph_node_detail_neighbors_total_is_true_count_not_list_length():
    """⭐⭐⭐ 「关联节点 (N)」的 N 必须是**真总数**, 不是"这一页有几条"。

    8-U 实测: 邻居列表有 LIMIT 50, 而界面把 len(neighbors) 当总数
    ⇒ 关联超过 50 条时, 那个数是**一句假话**。

    ⇒ 造 2 条邻居但总数 7 ⇒ 断言 neighbors_total == 7(而不是 2)。
    """
    from app.kg import queries

    neighbors = [
        {"name": f"节点-{i}", "labels": ["Feature"], "rel": "RELATED_TO", "direction": "out"}
        for i in range(2)
    ]
    mock_driver, _ = _mock_neo4j(queries, neighbors=neighbors, total=7)

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("eid-1", permitted_doc_ids=["d1"], user_id="u1")

    assert out is not None
    assert len(out["neighbors"]) == 2
    assert out.get("neighbors_total") == 7, (
        f"neighbors_total 必须是真总数 7, 实际 {out.get('neighbors_total')!r} "
        "⇒ 它取的是这一页的长度"
    )


def test_graph_neighbor_and_count_queries_share_the_same_visibility_predicate():
    """⭐⭐⭐ 邻居列表与邻居计数必须走**同一个**可见性谓词。

    8-U 修掉的两条:
      ① 抽屉的邻居查询此前是 Python 里另写的一套(而且**没管 read_deny_user**)
         ⇒ 抽屉能看到主图谱里已被拉黑的文档;
      ② 计数查询若不过滤, "共 N 条"会把用户看不见的节点算进去。

    ⇒ 断言: 两条 Cypher 的 WHERE 片段**逐字相同**, 且都含 read_deny_user。
    """
    from app.kg import queries

    mock_driver, sess = _mock_neo4j(queries, neighbors=[], total=0)

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        queries.get_node_detail("eid-1", permitted_doc_ids=["d1"], user_id="u1")

    cypher_calls = [c.args[0] for c in sess.run.call_args_list if c.args]
    assert len(cypher_calls) == 3, f"期望 3 次查询, 实际 {len(cypher_calls)} ⇒ 实现变了"

    neighbor_cypher = cypher_calls[1]
    count_cypher = cypher_calls[2]

    # ⭐⭐ 两条查询的 WHERE 片段必须逐字相同
    marker = "WHERE elementId(n) = $eid"
    assert marker in neighbor_cypher, f"邻居查询形状变了: {neighbor_cypher!r}"
    assert marker in count_cypher, f"计数查询形状变了: {count_cypher!r}"
    # ⚠️ 只比 WHERE 谓词部分 —— 后面的 RETURN 子句本来就该不同
    #   (一个投影邻居字段, 一个 count)。
    n_where = neighbor_cypher.split(marker, 1)[1].split("RETURN", 1)[0]
    c_where = count_cypher.split(marker, 1)[1].split("RETURN", 1)[0]
    assert n_where == c_where, (
        "邻居列表与邻居计数用了**不同的**可见性谓词 ⇒ "
        f"『共 N 条』与列表不是同一个集合\n列表: {n_where!r}\n计数: {c_where!r}"
    )

    # ⭐⭐⭐ 而且谓词必须含 read_deny_user —— 8-U 之前这里是缺的
    assert "read_deny_user" in n_where, (
        f"邻居可见性谓词没管 read_deny_user ⇒ 抽屉能看到已被拉黑的文档: {n_where!r}"
    )


def test_graph_node_detail_without_permission_filter_reports_unfiltered_total():
    """⭐ 正对照: permitted_doc_ids=None (admin) ⇒ 不过滤, 计数就是全部。

    防止"永远加过滤"这种改动把 admin 的图谱也一起削掉 —— 那是把修复做过头。
    """
    from app.kg import queries

    mock_driver, sess = _mock_neo4j(queries, neighbors=[], total=5)

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("eid-1", permitted_doc_ids=None, user_id=None)

    assert out is not None
    assert out.get("neighbors_total") == 5
    cypher_calls = [c.args[0] for c in sess.run.call_args_list if c.args]
    assert "permitted_doc_ids" not in cypher_calls[1], (
        "admin 路径不该带权限谓词 ⇒ 会被削掉自己可见的节点"
    )

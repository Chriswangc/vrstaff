# 切片 1 测试分诊 · 桶 G（数字真值守卫）

> 分诊人：桶 G 执行者　|　日期：2026-12-06　|　作业书：主会话当面派发
> 范围：`backend/tests/test_number_truth_source.py`（**1 个文件 / 23 条用例**）。
> ⚠️ 本桶**只动**：
> - `backend/tests/test_number_truth_source.py`（改写）
> - `backend/scripts/dev/probe_slice1_number_truth_red.py`（**新增**，自证红探针）
> - 本记录文件 `docs/baseline/slice1-triage-G.md`（**新增**）
>
> 未动：`backend/app/**`（含 `app/packs/**`、`app/tasks/**`、`app/api/tasks.py`）、
> `backend/tests/data/*.json`（覆盖矩阵归主会话）、`backend/tests/conftest.py`、
> 前端、其它桶文件、`docs/baseline/mutation-matrix-freeze.md`（生成产物）。
>
> 判定口径依据：`docs/baseline/guard-ledger.md` §2.2「守卫随功能同生共死」+
> 规约决策 70。

---

## 一、结论速览

| 处置 | 数量 | 用例 |
|---|---|---|
| **R1 删** | 0 | —— 一条都没删：守的不变量在切片 1 后**全部仍然成立**（只是断言对象换了） |
| **R2 改写移植** | 7 | 6 条**原本就红**（旧员工 id 查不到人）+ 1 条顺带对齐（`hr_assistant` → 包派生） |
| **R3 保留不动** | 16 | 本来就绿，未改一行 |
| **合计** | 23 | 处置后 **23 passed / 0 failed** |

⭐ **为什么一条都不删**：这个文件守的是**承重墙语义**（界面上的数字必须指向后端算出来的真值），
而这些语义**住在活着的代码里**（`app/tasks/office.py` / `app/tasks/repo.py` / `app/api/tasks.py`），
切片 1 只改了「**名册从哪来**」（Python 画像 → 领域包），**没改「数字怎么算」**。
⇒ 不变量在，落点变了 ⇒ 全部 **R2 改写移植**，一条都没弱化。

---

## 二、失败根因（改写前 6 条红）

切片 1 之后名册由**领域包派生**（`app/packs/employees.py::load_employees` ← `packs/<id>/pack.yaml` 的 `employees:`），
当前包 `packs/it_support/pack.yaml` 只声明 **2 个岗位**：`it_support` / `hr_assistant`。

而本文件原来写死的是**旧编排时代的 4 个员工 id** ⇒：

| 旧 id | 后果 |
|---|---|
| `finance` / `sales` / `ops` / `researcher` | 名册里**根本不存在** ⇒ `list_employees` 查不到 ⇒ KeyError；`office_employee_detail` ⇒ **404** |

实测（改写前）：

```
6 failed, 17 passed
- test_roster_and_office_agree_on_work_state_for_every_kind_of_load  (名册里没有 finance)
- test_roster_work_state_is_not_running_when_only_waiting_approval    (KeyError: 'sales')
- test_roster_work_state_is_idle_when_no_tasks_at_all                  (KeyError: 'researcher')
- test_roster_keeps_legacy_status_field_for_backward_compat            (KeyError: 'finance')
- test_office_detail_task_total_is_the_true_total_not_the_page_length (404 Employee not found: finance)
- test_office_overview_active_task_count_matches_detail                (404 Employee not found: ops)
```

---

## 三、逐用例结论

| 用例 | 处置 | 理由（不变量在不在 / 落点在哪） |
|---|---|---|
| `test_roster_and_office_agree_on_work_state_for_every_kind_of_load` | **R2 改写** | 守的是「**名册与办公室对同一个人必须给同一个答案**」（跨端点对账，两个端点各自独立读库）。不变量**完全在**（`app/api/tasks.py::_employee_work_states` 与 `_office_employee_payload` 共用 `office.py::derive_work_state_from_counts`）。落点没变 ⇒ 只是**断言对象**从写死的旧 id 换成包派生的真实员工。⚠️ 负载场景**按时间线分三步铺开**（见 §四），四种负载一条不少地被对账过 |
| `test_roster_work_state_is_not_running_when_only_waiting_approval` | **R2 改写** | 守的是「**只有等审批任务时不算在执行**」。不变量在（`app/tasks/office.py::WORK_STATE_GROUPS` 把 `WAITING_APPROVAL` 单列一态 + 优先级 `running > awaiting_approval > queued`）。只换断言对象。⭐ 并**补上了同一条用例里的正对照**（另一个人无任务 ⇒ 必须 idle）——原用例把正对照放在下一条用例里，改写后仍在下一条，且这一条也顺手加了对照 |
| `test_roster_work_state_is_idle_when_no_tasks_at_all` | **R2 改写** | 守的是「**真的没活 ⇒ idle 而不是 unknown**」——这是仓库里「必须有正对照，否则『永远返回 unknown』的实现也能让所有断言全绿」那条纪律的落点。不变量在。**断言对象从 `researcher` 换成包派生的两个岗位**（两个都断言 ⇒ 对照更强，不是更弱） |
| `test_roster_keeps_legacy_status_field_for_backward_compat` | **R2 改写** | 守的是「名册**保留旧 `status` 字段**（busy/idle）+ 钉住新旧口径的已知差异」。不变量在（`app/api/tasks.py::list_employees` 仍下发 `status`）。只换断言对象 |
| `test_office_detail_task_total_is_the_true_total_not_the_page_length` | **R2 改写** | 守的是「抽屉标题的 N 是**真总数**不是页长」（造 60 条顶穿 limit=20）。不变量在（`office_employee_detail` 用 `repo.count_tasks`）。只换断言对象 |
| `test_office_overview_active_task_count_matches_detail` | **R2 改写** | 守的是「概览与详情对**同一个人**给出同一个 `active_task_count`」（两条路径各自读库）。不变量在。只换断言对象 |
| `test_office_detail_active_task_count_is_aggregate_not_page_length` | **R2 改写（顺带对齐）** | 本来就绿（它写死的 `hr_assistant` **恰好**是包里的岗位 id ⇒ 侥幸没红）。但同文件其它用例都改成包派生 ⇒ 统一改成 `_pack_employee_ids()`，口径一致（不改断言强度） |
| `test_employee_status_counts_excludes_terminal_and_is_not_capped` | **R2 改写（顺带对齐）** | 同上：写死的 `researcher` 不在包里，**纯数据层**用例所以侥幸没红，但断言落在"不存在的人"上 ⇒ 改为包派生 |
| 其余 16 条（`test_roster_work_state_is_unknown_when_the_judgement_is_unavailable` / `test_derive_work_state_from_counts_*` / 图谱三条 / …） | **R3 保留不动** | 本来就绿、与名册员工 id 无关（纯函数 / 聚合计数 / 图谱 Cypher）⇒ 未改一行 |

---

## 四、承重墙语义逐条对照（一条没减）

| 作业书点名的语义 | 改写前 | 改写后 | 结论 |
|---|---|---|---|
| 名册与办公室对同一个人的忙闲判定必须一致（跨端点对账） | 4 个写死 id 同时对账 | 2 个包派生 id，**分三步**把负载依次推过 queued → running → awaiting_approval，**每步都重新读两个端点对账** | ✅ 保留（且覆盖的负载种类一条不少） |
| 只有等审批时不算在执行 | `sales` 有一条 WAITING_APPROVAL | `it_support` 有一条 WAITING_APPROVAL ⇒ 断言 `== "awaiting_approval"` **且** `!= "running"` | ✅ 保留 |
| 没有任何任务 ⇒ 落在 idle 而不是 unknown | `researcher` 无任务 | **两个**包派生岗位都无任务 ⇒ 各自断言 idle（名册 + 办公室） | ✅ 保留（正对照更强） |
| 名册保留 legacy status 字段 | `finance.status == "busy"` | 包派生岗位 `status == "busy"` **且** `work_state == "awaiting_approval"`（钉住新旧口径差异） | ✅ 保留 |
| 办公室详情的任务总数是真总数不是这一页的长度 | `finance` 造 60 条 ⇒ page 20 / total 60 | 包派生岗位造 60 条 ⇒ page 20 / total 60，**外加数据层** `repo.count_tasks == 60` | ✅ 保留 |
| 办公室概览的 active_task_count 与详情一致 | `ops` 造 60 条 | 包派生岗位造 60 条 ⇒ 概览 60 / 详情 60 / 相等 | ✅ 保留 |

⭐ **为什么「分三步」而不是「两个人同时各占一种负载」**：
包只有 2 个岗位 ⇒ 没法让 4 个人同时各占一种负载。但**不变量是"两端点对同一个人一致"**，
不是"必须同时有 4 个人" ⇒ 正确做法是把**同一个人的负载沿时间线推过去**，
每推一步就重新读一次两个端点 ⇒ 四种负载（queued / running / awaiting_approval / idle）
**各被独立对账一次**，且 idle 那一步**天然带正对照**（另一个人始终无任务）。

---

## 五、写法纪律（为什么不是"断言查不到就是对的"）

改写**没有**用下面任何一种掏空手法：

- ❌ 没有 `pytest.skip`（跳过 = 没人守）
- ❌ 没有把断言改成"查不到这个 id ⇒ 404 是对的"（那是在断言一条**已消失**的旧事实）
- ❌ 没有删任何用例（本文件 23 条用例，改写前后条数不变）
- ❌ 没有弱化任何一条断言（逐条对照见 §四）
- ✅ 断言对象改成 **`app/packs/employees.py::load_employees()` 派生的真实名册员工**
  —— 场景落在**真实存在**的人身上，断言仍然是「**效果**」（两个端点给出同一个答案），
  不是「源码里出现了某个字面量」。

⭐ 新增辅助函数 `_pack_employee_ids()` 里有**一条前置断言**：
包少于 2 个岗位 ⇒ 直接失败并说明"造不出『一个在忙、一个空闲』的对照 ⇒ 前提不成立"
——**不许**在包被改小之后悄悄让这批守卫失去对照。

---

## 六、自证红探针（新增）

- `backend/scripts/dev/probe_slice1_number_truth_red.py`
- **8 条变异 → 8 条守卫全部实测变红**（逐条见下表）
- 默认跑**隔离副本**模式（把 `app/` + `tests/` + `scripts/` + 仓库根 `packs/` + `pyproject.toml`
  复制到临时目录再变异）⇒ **工作树一个字节都不动**（主会话正在并行跑测试 ⇒ 默认安全）。
  `--in-place` 可切到就地模式（按**字节**还原，Windows 上不把 LF 写成 CRLF）。
- ⚠️ 探针**必须串行**跑。

| # | 变异 | 期望变红的用例 | 实测 |
|---|---|---|---|
| 0 | `app/api/tasks.py`：名册自己写一份忙闲口径（不调 `derive_work_state_from_counts`） | `test_roster_and_office_agree_on_work_state_for_every_kind_of_load` | ✅ 1 failed |
| 1 | `app/tasks/office.py`：把 `WAITING_APPROVAL` 归进「执行中」组 | `test_roster_work_state_is_not_running_when_only_waiting_approval` | ✅ 1 failed |
| 2 | `app/tasks/office.py`：**没有任务**时返回 `unknown` 而不是 `idle` | `test_roster_work_state_is_idle_when_no_tasks_at_all` | ✅ 1 failed |
| 3 | `app/api/tasks.py`：名册对**没有任务**的员工回落 `unknown` | `test_roster_work_state_is_idle_when_no_tasks_at_all` | ✅ 1 failed |
| 4 | `app/api/tasks.py`：名册的旧 `status` 字段改成恒 `idle` | `test_roster_keeps_legacy_status_field_for_backward_compat` | ✅ 1 failed |
| 5 | `app/api/tasks.py`：`task_total` 取成这一页的长度 | `test_office_detail_task_total_is_the_true_total_not_the_page_length` | ✅ 1 failed |
| 6 | `app/api/tasks.py`：`active_task_count` 取成这一页的长度 | `test_office_overview_active_task_count_matches_detail` | ✅ 1 failed |
| 7 | `app/api/tasks.py`：详情里的聚合计数被换成这一页的任务行 | `test_office_detail_active_task_count_is_aggregate_not_page_length` | ✅ 1 failed |

⭐ 变异 #2 / #3 各打一次同一守卫 ⇒ **名册侧**与**办公室侧**的 idle 回落**分别**被证明
（不是"碰巧有一条红"）。

### 6.1 ⚠️ 就地模式的两个坑（已在本探针里修掉，其它探针也适用）

**实测踩到（2026-12-06）**：`--in-place` 跑第 3 条变异时，写 `app/tasks/office.py`
抛 `OSError: [Errno 22] Invalid argument`（Windows 上文件句柄短暂不可用，
大概率是并行进程/杀软在扫）⇒ **还原那一步跟着失败** ⇒ `office.py` 的
`return WORK_STATE_IDLE, waiting` 被**永久留在了** `WORK_STATE_UNKNOWN` 的
变异态 ⇒ **工作树被污染**（本人当场用 `git checkout --` 还原并核对 SHA256 一致）。

⇒ 本探针 accordingly 加了三道防线（**其它桶的 `probe_*_red.py` 建议照抄**）：
1. **写文件重试**（`_write_bytes_retry`，5 次、递增退避）—— 一次 `OSError`
   不再等于"产品文件留在变异态"；
2. **还原带校验**（`_restore`）：还原后**再读一次**比对原始字节；
   且若文件在探针运行期间被**外部**改过 ⇒ **不还原**（避免吃掉别人的改动），
   改为明确报告；
3. **收尾自检**：跑完逐个核对被碰过的文件是否已回到原始字节，不一致 ⇒ 退出码非 0
   并点名文件。

⇒ 修完后 `--in-place` 实测：`tasks.py` / `office.py` 的 SHA256 **跑前跑后完全一致**，
`git status` 干净。

---

## 七、自检记录

```
$ cd C:\codePlace\VRstaff\backend
$ .venv\Scripts\python.exe -m pytest tests/test_number_truth_source.py -q --no-header -p no:cacheprovider
23 passed in 8.62s

$ .venv\Scripts\python.exe -m pytest tests/test_number_truth_source.py tests/test_office_endpoint.py \
      tests/test_employees_roster_fields.py tests/tasks/ -q --no-header -p no:cacheprovider
260 passed, 1 warning in 67.22s

$ .venv\Scripts\python.exe -m ruff check app tests scripts
All checks passed!

$ .venv\Scripts\python.exe scripts/dev/probe_slice1_number_truth_red.py
✅ 8 条桶 G 守卫全部成功变红过一次

$ .venv\Scripts\python.exe scripts/dev/probe_slice1_number_truth_red.py --in-place
✅ 8 条桶 G 守卫全部成功变红过一次
# 跑前跑后 app/api/tasks.py 与 app/tasks/office.py 的 SHA256 完全一致（git status 干净）
```

（相邻守卫 `tests/test_backend_case_mutation_coverage_guard.py` + `tests/test_mutation_matrix_slice_ledger_guard.py`
也一并跑过：**17 passed** ⇒ 覆盖矩阵与切片台账没被本桶改坏。）

---

## 八、需要主会话处理 / 我没有权限改的点

1. ⭐ **覆盖矩阵登记（`backend/tests/data/backend_case_coverage.json`）**
   本桶**没有改任何用例名** ⇒ 矩阵里的 7 条登记仍然对得上（`test_backend_case_mutation_coverage_guard.py` 已验证绿）。
   ⇒ 但矩阵里**没有**为新写的 `_pack_employee_ids()` 之外的任何新性质登记 ⇒ 如果主会话要把
   「名册由包派生 ⇒ 断言对象必须真实存在」这条性质登记成一条**新的**覆盖项，
   需要在矩阵 + 变异注册表里补一条。**本桶未动这两个文件**（作业书明确划走）。

2. ⭐ **变异注册表里这 7 条历史变异**（`scripts/dev/ci_timeout_budget.py` 的注册项，
   目标文件 `app/api/tasks.py` / `app/tasks/repo.py` / `app/kg/queries.py`）
   **锚点全部仍在**（本桶没动产品代码）⇒ 变异矩阵仍能打红。
   ⚠️ 但其中「名册自己写了一份忙闲口径」那条的**期望红因**会落在**改写后的用例**上
   （本桶探针变异 #0 实测：该用例确实变红）⇒ 矩阵不用改。

3. **产品侧无需改动**：本桶的失败**全部**是「测试里写死了旧员工 id」，
   产品代码（`app/api/tasks.py` / `app/tasks/office.py` / `app/tasks/repo.py`）
   在切片 1 之后的形状是**正确的**（名册从包派生、详情对不存在的员工 404、
   概览与详情共用同一个聚合计数）。
   ⚠️ 唯一值得主会话判断的一点见 §九。

---

## 九、发现的一个真实缺口（观察项，本桶未改产品代码）

**办公室详情的 `active_task_count` 与概览的口径来源不完全对称**（可观察，但当前**不违反**任何断言）：

- 概览 `list_office`：`active_task_count = sum(status_counts.values())`，其中 `status_counts`
  来自 `repo.employee_status_counts()`（**聚合计数，不受 limit 影响**）✅
- 详情 `office_employee_detail`：**同一个** `_office_employee_payload`、**同一个**
  `sum(status_counts.values())`、`status_counts` 也来自 `repo.employee_status_counts()` ✅

⇒ 两者其实**同源**，本桶探针变异 #7（把详情里的聚合计数换成页长）实测能打红
⇒ **口径是对称的**，此处无缺口。

⚠️ 真正值得主会话看一眼的是**另一个**方向（不属于本桶，也不是失败项）：
`office_employee_detail` 对**不在包里**的员工返回 404，而 `list_office` 只列包里的员工 ——
两者一致，**没问题**；但 `app/api/tasks.py::create_task` / `trigger_hook` 里
**创建任务**时对员工 id 的校验口径与名册不完全一致（`trigger_hook` 校验了
`load_employees()`，而 `create_task` 不校验）⇒ 可以造出"给不存在的人建任务"的记录。
**这不影响本文件的任何断言**（本文件的所有断言对象都是真实名册员工），
故只作为观察项报告，**未擅自改产品代码**。

# mypy 存量分组消化 + 待补测第一批 · 批次 8-AI（2026-11-06）

> 迭代批次。8-AG 交付报告 §5 的「mypy CI 接线与存量消化」第一步：按错误类型分组
> 消化存量（143 → 109，-34），并揪出 **1 个真 bug**；待补测清单启动第一批清理。

## 1. 基线与结果

| 指标 | 批前 | 批后 |
|---|---|---|
| mypy 错误总数 | **143** / 48 文件 | **109** / 42 文件（-34） |
| return-value + func-returns-value | 17 | **0** |
| attr-defined | 9 | **0** |
| 基线存档 | `/tmp/mypy_8ai_baseline.txt`（143 条全量） | 报告本节为账 |

## 2. 真 bug：mcp 异步工具路径的协程没跑完（mypy 揪出）

`mcp_client._acall`（StructuredTool 的 `coroutine=` 分支，即 **LangGraph ainvoke
下的工具调用路径**）曾把 `_aexecutor(t, a)` 这个**未 await 的协程对象**直接当
executor 返回值交给同步总线 ⇒ `outcome.result` 是 coroutine，渲染层字符串化 ⇒
异步调用拿到 `"<coroutine ...>"` 垃圾，而**账本记 EXECUTED** —— 审计与实际分叉。

- 为什么一直没暴露：既有用例全是同步路径（`func=_call`），`coroutine=` 从未被
  任何测试跑到 —— mypy 的 [return-value] 是第一个看见它的。
- 修法：executor 侧 `_await_coro_in_new_loop(coro)` —— 宿主无循环直接
  `asyncio.run`；宿主在 LangGraph 运行循环上 ⇒ 协程投递到**独立线程的新循环**
  （与 graph_rag 第五路同族手法）。总线全部闸门/幂等/审计照走同步路径，
  唯一收口点不变（exit-point guard 语义保持）。
- 守卫：`TestAsyncToolPath::test_coroutine_path_runs_the_real_result`
  （wiring 文件里第一条异步路径用例）；变异 `mcp 异步工具路径的协程没跑完就交
  总线`，--only 实跑 RED（变异态 stderr 出现 `coroutine was never awaited`）。

## 3. 类型组消化（全部真修，无Any 糊墙）

| 文件 | 修法 |
|---|---|
| `tasks/repo.py`（11 条） | `_row_to_dict -> dict \| None`（诚实标注）+ 新增 `_rows_to_dicts`（fetchall 批量收拢，10 处 comprehension 收口）；4 处 `cur.lastrowid` assert（AUTOINCREMENT 语义）；decide_approval 尾部 3 处「CAS 后重读不可能为 None」assert；`__main__` 自检块 4 处 None 防御 |
| `api/tasks.py`（2 条） | create 端点「刚建必存在」assert；trigger_hook 返回标注 `dict \| JSONResponse` + **`response_model=None`**（FastAPI 拒用联合建校验字段——首次落地时炸掉整个 app import，被健康守卫当场抓回） |
| `graph/supervisor.py`（6 条） | `_AGENT_CLASS_BY_NODE: dict[str, type[BaseAgent]]`（output_key 类属性可解析）；名册循环变量 `spec` → `emp_spec`（与派单规则循环的 IntentSpec 同名重绑定，mypy 按首类型查后续属性——可读性修正） |
| `graph/dispatch_log.py` | comprehension 的 isinstance 不收窄输出表达式 → 显式循环 |
| `main.py` | **死表达式**：`verify_connectivity() or True` 恒 True（成功即 None）→ 具名 `_neo4j_handshake` |
| `utils/watchdog.py` / `embedding_client.py` | `box`/`items` 值类型 object → Any（泛型返还/comparator）——⚠️ 两处都漏补 `Any` 导入被 ruff F821 当场抓回（工具链在岗） |
| `chunking/recursive.py` | `chunks: list[Chunk]` → `list[str]`（全程装 str，返回前才包 Chunk——纯标注错） |
| `ingestion/parser.py` | `docx_oxml.ns` 模块属性访问 mypy 看不见 → 显式 `from docx.oxml.ns import qn` |
| `actions/resume.py`（2 条） | 自检块 `seen.append(x) or "TKT-1"` 单行 lambda → 具名桩函数 |

## 4. 待补测第一批（409 → 结构性展开）

- 3 条新变异 --only 实跑 RED（证据快照 `8AI-mutation-case-map.snapshot.json`，
  3 用例）：
  - `mcp 异步工具路径的协程没跑完就交总线`（§2）
  - `建审批单却把挂起结果丢掉`（冲 atomic 用例：挂起必须真翻转+留审计）
  - `CAS 落空被谎报成挂起成功`（冲 miss 用例：best-effort 语义）
- **账目如实展开**：`tests/actions/test_mcp_wiring.py` 因首条变异打它而**首次进
  受管集合**（130 文件），其 10 条历史用例随之入账 ⇒ 待补测 409 → 416（净 +7 =
  浮出的存量，不是回归）。这是「清单 ≠ 覆盖」换马甲的又一实证：没进管理的文件
  里的未证明用例，账目根本看不见。
- 注册表：1063 → **1066**（+3），check-anchors 全部恰好命中 1 次。

## 5. 变异测试反推出守卫太弱（1 处加强）

[w5] 出口守卫变异（executor= 消失）曾假绿：`test_bus_executor_is_actually_held_
by_the_bus` 是**子串存在性检查**——变异只破坏一处构造，另一处（修好的 _acall）
仍含 `ActionBus(executor=` ⇒ 检查照样过。加强为「**每一处** ActionBus 构造都
必须带 executor=」（regex 全量对账）——加强后变异变红，守卫语义按本意收严。

## 6. 顺带与遗留

- `data/seed_data.py` 死变量 `faq_tags`（data/ 纳入 ruff 检查面暴露）。
- 锚点随动：[w5] 出口守卫变异锚点从「_call+_acall 连续块」收紧到 _call 单行
  （async 修复插入打断连续块——check-anchors 当场抓出）。
- mypy 剩余 109 条：arg-type 50 / assignment 28 / index 8 …——**下一批**继续分组
  消化；CI 接线仍留待超时预算批次。
- 待补测剩余 416 条：mcp_wiring 浮出的 9 条是下一批首选（同文件同 fixture，边际
  成本最低）。

# mypy 三批(chat 清零) + office 推导层变异 · 批次 8-AK（2026-11-06）

> 迭代批次。8-AJ 队列：chat.py 10 条（最大单文件）+ 待补测下一簇（office）。

## 1. mypy 三批：86 → **62**（累计 143 → 62，-81）

- **chat.py 10 条清零**：`_resolve_permitted_doc_ids` 标注诚实化（体内已有
  `if user is None: return []` 防御）；`astream_events` config 兜底 `{}`（overload
  不收 None，运行时等价）；`graph_input` 双型标注（恢复路径 Command / 常规
  state dict，字符串前向引用形式避免 Any 未导入——ruff F821 与运行时 NameError
  双面抓过一次）；`history_msgs: list[BaseMessage]`；cited index None 防御。
- **mcp_client 6 条清零**：两处 stdio `command` assert 收窄（config 脏数据
  fail-loud）；`contents` 三段 or 兜底；`fields: dict[str, Any]`（create_model
  动态 kwargs）。
- **supervisor 6 条清零**：`_AGENT_BY_NODE` 标注 Any（callable 不是合法类型）；
  `user_message` 联合标注（langchain content 双型）；dispatch_log 兜底 `or []`；
  条件边映射提炼 **`_routing_map()`**（`{**x, "k": v}` 字面量 join 的 mypy 推断
  过严——显式构造消掉，顺带两处重复合一）。
- 族 C（`= None` 默认标注）10 条：code_search×3 / entity_linker×3 /
  kg/queries / chroma_store×2 / text2cypher。
- 族 A/B：`msg.content` 联合收窄 helper `base.message_text`（6 文件 8 处）；
  `chat_invoke` 签名放宽 `BaseChatModel | Runnable`（调用方常传 bind_tools
  返回值，4 条清）。
- ⚠️ 过程自伤 2 次被当场抓回：`Any` 未导入（ruff F821——字符串前向引用里
  pyflakes 也查名字）；`cmd` 锚点不唯一（两处同款代码，都该 assert——都修）。

## 2. office 推导层 3 条变异（待补测 416 → **403**）

office 的三条设计不变量（AGENTS office 节）各配一条变异，3/3 --only RED，
证据入 `8AK` 快照（11 用例）：

| 不变量 | 变异 |
|---|---|
| `waiting_approval_count` 独立计数（两事实不互吞） | waiting 累计摘除 |
| unknown 必须可区分（算不出来 ≠ 空闲） | `_state_from_groups` 的 unknown 返回摘除 |
| 主状态优先级（WORK_STATE_PRIORITY 顺序） | 优先级空表 ⇒ 永远落 idle |

**排障过程账**：waiting/unknown 两条首跑绿——变异锚在**行版**
`derive_work_state`，而 `/api/office` 端点走的是**计数版**
`derive_work_state_from_counts`（8-U 双入口设计）+ degraded 分支直接返回常量。
targets 补 `tests/test_office_derivation.py`（纯函数直测，18 条）后全红。
教训：**变异 targets 必须覆盖被测行为的真实入口**——双入口函数要两边都验。

## 3. 账目

- 注册表 1075 → **1078**（+3），check-anchors 全部恰好命中 1 次
- 待补测：416 → **403**；矩阵 130 文件/523 登记/427 豁免
- mypy：86 → **62**（剩余 arg-type/assignment 长尾，下一批继续）

## 4. 验证

域测试（health/actions/tasks/graph/retrieval/main/observability/rrf）
+ 主套件全量 + evaluation/learn + multihop 闸 —— 数字见提交信息。

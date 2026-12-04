# P9 RRF 去重键 + seed 向量路如实汇报 · 批次 8-AH（2026-11-06）

> 迭代批次。上一批 8-AG 交付报告 §5 明确「P9 另起一批，用多跳套件当闸」——本批即该批。
> 同批处理 AGENTS §210 留的 seed 尾巴，并闭环 Mimosa 深度扫描的 2 条生产 HIGH 分析。

## 1. Mimosa 深度扫描发现的定级（分析，非盲修）

| 发现 | 定级 | 依据 |
|---|---|---|
| SQL 注入 `app/utils/sqlite_util.py:83` | **误报** | f-string 拼的是模块级 int 常量 `BUSY_TIMEOUT_MS`，非外部输入；PRAGMA 不支持参数绑定，常量拼接是标准写法 |
| SSRF `app/api/extensions.py:542` | **已有防线** | 探活先过 `_validate_url`（拦协议/回环/私有/link-local/元数据，检索通路同一道闸）；剩余缺口 = 普通域名不做 DNS 解析（DNS rebinding，代码注释自述的已知取舍）——列入出方案清单 |
| 其余 5 条 | 开发工具/评估 bench | 均在 `scripts/dev/` 或非安全语境，不进生产面 |

## 2. P9：RRF 去重键（状态看板 ❌→✅）

`graph_rag.py::rrf_fuse` 曾用 `content[:100]` 做去重键——同前缀不同事实被合并、
RRF 分数灌进同一桶。改**三级键**：①有 id ⇒ id；②无 id ⇒ 全文 sha256 摘要；
③空内容跳过。⚠️ 比原报告 §225 建议的「回落 content[:100]」更彻底：那种兜底
过不了状态看板判据 `_p9_fixed`（它用"无 id 同前缀"场景），连文档自己的修法
都会让看板红——以看板判据为准反推兜底设计。

- 守卫：`tests/retrieval/test_rrf_dedup_key_guard.py`（5 条：同 id 合并/异 id 同
  前缀分开/无 id 同文合并/**无 id 同前缀异全文分开**（看板判据原文）/id=None）
- 变异：`RRF 去重键回潮成 content[:100]`，--only 实跑 RED（3 用例）
- **闸**（P9 动了检索融合，文档钦定）：multihop **6/6** + 黄金集冒烟门禁通过，
  均在**最终字节**（三级键）上重跑
- 看板：`ai-system-optimization-2026-10-04.md` §0 P9 行 ❌→✅（行为判据对账绿）

## 3. seed 向量路如实汇报（AGENTS §210 尾巴）

`seed_data.py::seed_retrieval` 向量路写入后**回读行数校验**（`get_all`，与 BM25
路的同款先例对齐）：回读 ≠ 写入 或 add 抛异常 ⇒ stderr 显式 ERROR +
`seed_retrieval` 返回 False ⇒ main 汇总打 `Milvus:✗` 且退出码 1 ⇒ start.sh
显式 warn（继续启动，运行时 BM25 降级哲学不变）。此前：WARN 吞掉后照样
`return True`，汇总打 `Milvus:✓` 而 faqs=0（2026-11-04 实测一晚的撒谎点）。

- 守卫：`tests/test_seed_vector_count_guard.py`（3 条：回读不等 False+ERROR /
  add 异常 False / 相等 True）+ 既有 `test_seed_retrieval_import_order`
  调用序列断言跟随（`clear→add→get_all`）+ 替身补 `get_all`（替身纪律：
  生产新增调用，替身必须实现）
- 变异：`seed 向量路回读校验被还原成 WARN-continue-True`，--only 实跑 RED（2 用例）
- 证据：`8AH-mutation-case-map.snapshot.json`（2 条 / 5 用例）入合并视图，
  矩阵重建（129 文件/522 登记/409 待补测）

## 4. 顺手

- `data/seed_data.py` 死变量 `faq_tags` 清理（data/ 首次纳入 ruff 检查面暴露）
- ci.yml `@budget entries: 1061 → 1063`（+2 变异）+ 8-AH 诚实账目注释

## 5. 出方案不实施（本批评估后新增）

- **DNS rebinding 校验**（custom_api_client）：需 resolver + 连接前后双校验，
  demo 价值低复杂度高——纵深防御已知取舍，多租户/生产化时再议
- Mimosa 其余 5 条 dev 工具发现：工具语境，不进生产面，维持现状

## 6. 验证汇总

rrf/seed/看板/矩阵/预算守卫全绿（19+23+36 passed 各段）· check-anchors **1063** ✓ ·
ruff（app/tests/data）✓ · multihop 6/6 + 冒烟门禁（最终字节）✓ · 2/2 变异 RED ✓

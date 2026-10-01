# Mimosa 安全扫描发现项裁定（2026-10-01）

> 背景：Mimosa 提交门禁（PreToolUse hook）在 `git commit` 前扫描全仓并**强制拦截**高危发现。
> 本次优化工作（性能/缺陷修复共 5 个工作包）的提交被该门禁阻塞。本文档对全部发现项
> 逐条给出裁定依据，供最终决策（豁免/基线登记/整改）参考。
>
> 结论先行：**剩余 13 项高危均为误报或可接受风险**，与 `deliverables/engineering-assurance/`
> 中 2026-09-20/21 两轮人工评审"tests/ 凭据全部为误报"的结论一致。真实可整改项
> （8 个一次性探针文件）已删除。

## 一、已执行的整改（真实问题）

| 项 | 处置 | 依据 |
|---|---|---|
| `backend/_e2e_probe.py` 等全部 8 个 `_*probe.py`（含 `_bm25_probe.py`、`_scan_probe.py`） | **删除** | 文件自述"临时探针用完即删"，`.gitignore` 已有同类约定；路径穿越标记源于其一次性脚本写法 |

删除后 hook 拦截数从 25 高危降至 18，再经密封扫描复核（见下）。

## 二、密封扫描记录

- scanId: `scan-2026-09-30T20-56-00.460Z-0d23b1415e36`
- seal: `sha256:b12003a950d88232d8ad8b351420acb6e6221d0e9a58f63446a0c88d23389f0d`
- findings: 15（14 high / 1 low），依赖风险 0
- 产物目录: `~/.mimosa/security-scans/project-0033948a1e5fff29e3901b1d/scan-2026-09-30T20-56-00.460Z-0d23b1415e36/`

## 三、逐条裁定（删除探针后剩余 13 项）

### A. 测试硬编码凭据（9 项，全部误报）

| 位置 | 标记内容 | 裁定 |
|---|---|---|
| `tests/test_llm_factory.py:362/370/381` | `"sk-deepseek-only"` | **防串 key 哨兵**：断言 minimax 决不借用 DEEPSEEK_API_KEY（`assert cfg.api_key != "sk-deepseek-only"`）。该字符串是行为验证锚点，不是凭据 |
| `tests/test_api_auth_integration.py:382/394` | 测试登录密码 | 假 fixture（`admin123456` 系测试种子用户密码），09-20 人工评审已裁定误报 |
| `tests/test_decision_client.py:52/306` | 假 API Key | 判定模型传输层的离线替身 fixture，无真实 key |
| `tests/test_weknora_client.py:50/80` | `"test-key"` + `kb.example.com` | 明显测试桩（example 域名 + mock settings） |

**共性依据**：改写这些哨兵串（如动态拼接）属于迎合模式匹配的形式合规，会降低测试可读性
且不减少任何真实风险（字符串本就不是凭据）。未采纳。

### B. 路径穿越（2 项，误报）

| 位置 | 代码 | 裁定 |
|---|---|---|
| `app/retrieval/bm25.py:148`（save）/ `:156`（load） | `open(path, "wb")`，path 来自 `settings.BM25_INDEX_PATH` | path 由管理员配置注入，无任何用户输入可达该参数。pickle 反序列化的也是本机索引文件。若要满足扫描器需把 pickle 换成可校验格式——rank_bm25 对象无法 JSON 化，改造成本与风险不成比例。**接受为内部工具固有风险** |
| `app/evaluation/judgment_bench.py:876` | 报告写入 `REPORT_DIR / f"judgment_bench_{stamp}.json"` | 固定目录 + 时间戳文件名，无外部输入。误报 |

### C. SQL 注入（1 项，误报）

| 位置 | 代码 | 裁定 |
|---|---|---|
| `migrate_permissions.py:98` | `f"ALTER TABLE documents ADD COLUMN {col} {typedef}"` | 插值来自函数内**硬编码字面量列表**（7 个固定列名），且 SQLite DDL 本就无法参数化。同类写法在 `app/ingestion/ingest.py:103`（同源逻辑）。误报 |

### D. SSRF（1 项，已加固）

| 位置 | 代码 | 裁定 |
|---|---|---|
| `app/retrieval/weknora_client.py` | `httpx.post(url...)`，url = `settings.WEKNORA_BASE_URL` + kb_id | 原状：管理员配置驱动、无用户输入可达——可接受风险。**本次已顺带加固**（并发化改造时按 P0-04 同源方案）：复用 `custom_api_client._validate_url`（协议白名单 + 私网/环回/link-local/元数据地址拦截，`VRSTAFF_ALLOW_PRIVATE_NETWORK=true` 可放宽联调）、`follow_redirects=False` 防重定向绕过。URL 来自配置而非请求，DNS rebinding 面向"用户可控域名"场景，此处不适用 |

### E. 低危（1 项）

| 位置 | 代码 | 裁定 |
|---|---|---|
| `app/evaluation/judgment_bench.py:505` | 弱随机数 | bootstrap 自助法重采样用 `random`，统计用途非安全用途。合理使用 |

## 四、遗留决策（需人工确认）

门禁在上述裁定后仍会拦截 commit（其内置扫描器按模式匹配，无法识别"哨兵字符串/配置驱动路径"的语义）。
可选路径：

1. **调整门禁策略**：对 `tests/**` 的凭据类发现、settings 驱动的路径类发现建立豁免/基线登记；
2. **接受现状**：人工确认本裁定后放行本次及后续提交；
3. **形式合规**（不推荐）：改写哨兵串/加路径断言以通过扫描器，牺牲可读性换取绿灯。

## 五、本次扫描的附带收获

- `test_mcp_client.py` 四个测试是**假绿**（函数体 `pass` / 断言误粘进 helper 的 return 之后不可达）——已修复为真测试；
- `test_embedding_client.py` 的 encode 替身违反生产契约（固定 2 行返回）——已按契约修正（约定 #14）。

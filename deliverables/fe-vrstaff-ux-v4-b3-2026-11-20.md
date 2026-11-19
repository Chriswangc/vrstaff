# 前端交付报告 · 批次 UX-v4-B3（后端 B3 契约同步）

> 交付人：前端工程师　日期：2026-11-20
> 分支：`feature/fe-ux-v4-b3-2026-11-20`（工作树 `C:\codePlace\VRstaff\.wtfe5`）
> 基线：`8d39c9e`（UX-v4 中途存档，**未验证状态**，见「继承的欠账」一节）
> 上游契约：后端 `be/b3-funnel-2026-11-19` @ `de4c89a`（`deliverables/be-vrstaff-b3-funnel-2026-11-19.md` §5）

---

## 0. 结论先行

后端 B3 改了漏斗口径，前端**三处 UI 语义必须跟着改**，本批全部落地并验证：

| 后端契约变化 | 前端处理 | 落点 |
|---|---|---|
| 新增 `task_create_failed` / `skipped_other` 两个桶 | TS 类型补上（**可选键**），面板各占一格 | `src/api/autonomy.ts`、`AutonomyFunnel.tsx` |
| `llm_accepted` 与 `task_created` 不再同数 | **删掉**旧的「同数」说明，改画**真漏斗**：二筛采纳 → 建成任务，差值 = 建任务失败 | `AutonomyFunnel.tsx` |
| `prefilter_rejected` 不再重复计数 | 补上**预筛通过率**（前端派生，标注来源） | `AutonomyFunnel.tsx` |
| 投机段新增 `read_policy` | 新增「只读预跑可用性」块：`usable=false` 明说「跑不出东西」，`null` 说「未知」，不显示成「一切正常」 | `AutonomyReadPolicy.tsx` |

**后端零改动**（`backend/` 无 diff），未合并任何分支。

---

## 1. 改了什么

### 1.1 新增文件

| 文件 | 作用 |
|---|---|
| `frontend/src/components/AutonomyFunnel.tsx` | Trigger 过滤计数段：9 个语义磁贴 + **真漏斗块**（二筛采纳 → 建成任务 → 差额 = 建任务失败） |
| `frontend/src/components/AutonomyReadPolicy.tsx` | 投机只读预跑可用性块：状态卡 + 后端原文 + 员工×风险档**事实表** |
| `frontend/tests/autonomyContractParity.test.ts` | 前后端漏斗桶**同源守卫**（后端 `funnel_counts()` 的每个键，前端 `TriggerFunnel` 都必须声明） |
| `frontend/preview/{index.html,viewport.html,main.tsx,fixture.ts}` | 开发期**视觉自证**页：fetch 打桩 + 真实组件 + 真实 token 样式；不进应用构建 |

### 1.2 修改文件

| 文件 | 改动 |
|---|---|
| `frontend/src/api/autonomy.ts` | `TriggerFunnel` 加 `task_create_failed?` / `skipped_other?`（**可选**：B3 未合并时缺失 = 未知）；新增 `SpeculativeReadPolicy` 接口 + `speculative.read_policy?` |
| `frontend/src/components/AutonomyPanel.tsx` | 漏斗段换成 `<AutonomyFunnel>`（删掉「同数」说明与旧的平铺计数）；投机段插入 `<AutonomyReadPolicy>`；头部硬约束②的注释按 B3 改写 |
| `frontend/src/styles/views/workforce.css` | 新增 `.obs-autonomy-flow*`（漏斗块）、`.obs-autonomy-readpolicy*`（可用性块）、`.obs-autonomy-facts*`（事实表 + 窄屏横向滚动容器）；全部走 token，间距只用 8pt 栅格 |
| `frontend/tests/autonomyPanel.test.tsx` | 夹具按 B3 口径改写（`llm_accepted:3 / task_created:2 / task_create_failed:1`，三个恒等式自洽）；V6 改写成「真漏斗」守卫；新增 V10/V10b/V11/V12/V12b/V12c/V13/V14 |
| `frontend/src/components/fetchState.ts` | 两处**登记表**补登记（见「继承的欠账」） |
| `frontend/src/theme/antdTheme.ts` | 删掉一个**重复键** `Checkbox: {}`（WIP 存档带进来的编译错误） |
| `frontend/tsconfig.tests.json` | `include` 加 `preview` ⇒ 预览页也进类型检查（防它烂掉） |

### 1.3 「取不到 ≠ 没有」的三处纪律（本批核心）

1. **缺桶 = 未知**：B3 未合并的后端不返回新桶 ⇒ 该格显示「—」，**不是 0**；且漏斗块显示「口径未更新：后端未返回『建任务失败』桶 ⇒ 无法对账」，**不许**说「都建出任务了」。
2. **`prefilter_rejected` 分母为 0** ⇒ 通过率显示「—」，不是 0%。
3. **`read_policy` 三态分开**：`usable=false` → 「跑不出东西」；`usable=null` → 「未知」；段缺失（旧后端）→ 「未知」；段降级 → 「取不到」。

---

## 2. 怎么验证（命令 + 输出）

全部在 `C:\codePlace\VRstaff\.wtfe5\frontend`（Python 用主仓 venv：`C:\codePlace\VRstaff\backend\.venv`）。

```
> npx tsc --noEmit
tsc-src rc=0

> npx tsc -p tsconfig.tests.json --noEmit
tsc-tests rc=0

> npm run gen:tokens
[gen-tokens] tokens=184 → src/theme/tokens.gen.ts
> git diff --exit-code src/theme/tokens.gen.ts
rc=0                      # 生成物与仓库一致（手改生成物 = 0）

> npx vitest run
Test Files  103 passed (103)
     Tests  948 passed (948)

> npm run build
✓ built in 18.50s
```

后端侧（前端契约守卫 + e2e 锚点）：

```
> cd backend && .venv/Scripts/python.exe -m pytest \
    tests/test_frontend_case_mutation_coverage_guard.py \
    tests/test_frontend_measurement_backing_guard.py \
    tests/test_frontend_dag_topology_parity_guard.py \
    tests/test_readme_frontend_truth_guard.py -q
32 passed, 1 warning in 22.15s

> .venv/Scripts/python.exe -m scripts.dev.verify_e2e_catches_regressions --check-anchors
[check-anchors] ✅ 变异清单健康: 1127 条, 锚点全部恰好命中 1 次
```

视觉自证（真实组件 + 真实 token 样式，fetch 打桩喂 B3 口径夹具）：

```
> npx vite --port 5183 --strictPort     # 预览页 http://localhost:5183/preview/index.html
```

| 视口 | 证据文件 | 结论 |
|---|---|---|
| 1280 宽 | `dev-team/evidence/frontend-2026-11-19/fe-b3-autonomy-panel-1280-wide.png` | 漏斗块「二筛采纳 31 → 建成任务 27 / 差额 4 条」、可用性块（danger 底 + 后端原文 + 事实表）排版正常 |
| 375 窄 | `dev-team/evidence/frontend-2026-11-19/fe-b3-autonomy-panel-375-narrow.png` | 磁贴单列堆叠、漏斗块折行正常、事实表**横向滚动**（不裁表头） |

---

## 3. 影响面

- **只影响观测页「自主运行」页签**（`AutonomyPanel` 及其两个新子组件）。
- 后端**零改动**；端点路径、恒 200、权限 `task:read`、switches/patrol/watchdog 三段、四个 `super_agent.*` 默认值全部不动。
- 新增一个**预览页目录** `frontend/preview/`：只在本地 `npx vite` 下手动打开，不进 `index.html`、不进构建产物（`npm run build` 输出里没有它）。
- 未合并到任何分支；本分支与 `feature/fe-ux-v4-2026-11-19`、后端 `be/b3-funnel-2026-11-19` 是**三个并列分支**，合并顺序由技术总监定。

---

## 4. 怎么回滚

```
# 整批回退
git revert <本次 commit>
# 或直接弃用分支（前端代码未进任何发布分支）
git branch -D feature/fe-ux-v4-b3-2026-11-20
```

回滚成本：0（前端改动全部收敛在这一个分支，未进 `release/`）。

---

## 5. 继承的欠账（WIP 存档带进来的，本批顺手补上）

基线 `8d39c9e` 是**被打断的半成品**（提交信息明写「未验证」），它带进来三处**已红**的问题，本批一并修掉，否则整套用例跑不绿：

| 问题 | 现象 | 处理 |
|---|---|---|
| `antdTheme.ts` 重复键 `Checkbox: {}` | `tsc` TS1117 ⇒ **整个前端编译不过** | 删掉重复的那一处（两处都是空对象，等价） |
| `fetchState.ts` 消费点登记表缺 `antdTheme.ts` | 守卫把 antd 的 token 键名 `emptyTextPadding` 当成「空态声明」⇒ 假红 | 登记为豁免，理由写明「是 token 键名，不是空态声明」 |
| `fetchState.ts` 长度门控登记表缺 `AutonomyPanel.tsx` | D 组引入的 `{blockers.length > 0 && …}` 未登记 ⇒ 守卫红 | 登记 1 处，理由写明「空 = 前置满足（不是取不到）；降级时该段走 FetchNotice」 |

---

## 6. 已知风险 / 未验证项

1. **未做真实后端联调**：本批**没有**起后端、没有登录态 ⇒ 预览页用 fetch 打桩喂夹具。组件与样式是生产代码，**数据**是夹具。B3 合并后需按 `deliverables/be-vrstaff-b3-funnel-2026-11-19.md` §5 用真接口再核一次口径。
2. **B3 未合并时**：新增两桶显示「—」，漏斗块显示「口径未更新」—— 这是设计内的诚实态，不是 bug。
3. **投机任务表在 375px 下标题列折行**（antd `Table` 固有行为，不在本批改动面内）；事实表已改为横向滚动而不是裁表头。
4. **AI 应用工程师《数据形态规约》§1.3 的措辞写于旧口径**（`llm_accepted`/`task_created` 同数）⇒ 前端代码注释与本报告均以 B3 口径为准；该偏离后端已写进自己的交付报告交技术总监裁定。
5. 预览页 `frontend/preview/` 是**新增目录**：若技术总监认为仓库不该留开发期预览页，可整目录删除，不影响任何生产路径。

---

## 7. UX-v4 批剩余未做条目（本批**不含**，逐条列出）

用户问「页面以及各个地方你都优化完了吗」——**没有全部做完**。本批只做 B3 契约同步，UX-v4 剩余如下：

| 组 | 条目 | 状态 |
|---|---|---|
| A 组 · PRD | F-05 剩余（左缘对齐）、F-06（窄抽屉表格）、F-07 余下（antd token 映射收口，`antdComponentTokens.test.ts` 仍是半成品）、F-10（卡片网格满宽 + 超长文本）、F-13（样式层收编与死资产清理） | 未做 |
| B 组 · 设计 §5 | P1-2 / P1-6 / P1-7 / P1-10 / P1-11 / P1-13 / P1-14 / P1-15（8 条） | 未做 |
| C 组 | P2-1（19 条 codemod 快照类名改语义名） | 未做 |

原因：本次派单范围是**后端 B3 契约同步**（面板数据口径），A/B/C 三组是另一批（`feature/fe-ux-v4-2026-11-19`）的剩余工作，需在技术总监定的优先级下继续；C 组依赖 B 组的网格类名改名，按派单要求放最后做。

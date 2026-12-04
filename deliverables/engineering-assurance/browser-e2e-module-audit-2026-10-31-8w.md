# 浏览器级模块审计 · 批次 8-W —— 抽屉家族族 + e2e 竞态清扫（2026-10-31）

> **主题**：**抽屉**这个容器的家族 —— 它的外壳契约（模态 / 焦点 / 宽度）、
> 它的内容诚实性（装的是不是那个人 / 那一份文档）、它的生命周期（开 / 关 / 退场）。
> 外加一条**横切**纪律：浏览器级用例里的「读一次就判」。
>
> 8-I 盯「挂起追问的横幅说真话」，8-K 盯「搜索」，8-V 盯「会话生命周期」，
> **8-W 盯「抽屉」** —— 详情/预览/通知/图谱/员工，全都住在抽屉里。

---

## 0. 本批的授权与边界（如实声明）

- ⚠️ **问卷 60 秒超时自动选中推荐项 ⇒ 非用户确认，用户随时可改**（1 轮问卷，4 问）。
  选中的四项：① 主攻抽屉族 9 条；② 只改前端 + 守卫，**不动后端契约**；
  ③ e2e 竞态清扫**并进本批**一次清干净；④ **不投入**让变异脚本跑 Playwright spec。
- ⚠️ **改动只在工作区，未提交、未推送**（8-M~8-W 累积 340+ 个未提交文件）。
- ⚠️ 官方 `playwright@claude-plugins-official` 插件本轮**不可用** ⇒ 全程用项目自带
  `@playwright/test` 1.64 + **隔离 uvicorn 子进程** + **假 LLM** 跨进程桥接。
- ⚠️ 检索链路本机不可用（bge-m3 权重读不出）⇒ 后端永不下发 `sources`
  ⇒ 「引用来源跳转」那条浏览器级用例**本机跑不了**（由前端守卫覆盖）。

---

## 1. 事实层：抽屉族 9 条（结论**由本人逐条复核**，非采信子代理转述）

| # | 档 | 缺陷 | 后果 | 本批处置 |
|---|---|---|---|---|
| **D1** | 高 | 三个抽屉外壳（TraceRunDrawer / ExtensionManager / GraphView）**带全屏遮罩** | 开着抽屉左栏点不动 ⇒「切模块变便宜」被一个遮罩堵死 | ✅ 修（`mask={false}`） |
| **D2** | 中 | 同三个外壳宽度**写死 px**（720 / 560 / 400） | 窄屏上整个抽屉被推出视口，关闭按钮点不到 | ✅ 修（`min(x, 100vw)`） |
| **D3** | 高 | 换员工时**不清旧详情** | 抽屉里显示**上一个人**的姓名/岗位/状态（连 loading 都没有） | ✅ 修（切人即清） |
| **D4** | 中 | rc-drawer 默认 `autoFocus=true` + 硬编码 `aria-modal` + Tab 哨兵陷阱 | 抽屉一开就抢焦点，Tab 在抽屉里打转 | ⚠️ **部分修**（`autoFocus={false}` **+ `useDrawerEscape` 兜 ESC**）；`aria-modal` 硬编码 + Tab 哨兵 = **库层已知边界** |
| **D5** | 中 | 抽屉里再弹 Modal（框里套框） | 总表预览套 Modal ⇒ ESC 与遮罩互相抢 | ✅ **部分修**（预览改 inline；权限 Modal **保留模态**并记录理由） |
| **D6** | 低 | 两个抽屉绕过全局 drawer store | 「抽屉开着没有」有两个真相源 | ⚠️ **本批不做**，如实登记为已知边界 |
| **D7** | 低 | AppDrawer 关闭时**直接卸载** ⇒ rc-motion 的 leave 从未执行 | 抽屉是「瞬间消失」，没有滑出动画 | ✅ 修（关闭不卸载） |
| **D8** | 高 | 团队下拉把 403 **吞成空** + 静默写 `team_default` | 「没有团队」与「我没权限」分不清；用户没选却把归属改了 | ✅ 修（三态 + 不预选 + 未选不传） |
| **D9** | 中 | 引用来源的「高亮 + 预览」两条通道**都是死的** | `openPreviewAfterJump` **永久停在 true** | ✅ 修（删死通道，让唯一真路径生效） |

### 1.1 D9 为什么是「两条通道都是死的」——逐条复核

- `App.tsx::navigate()` 在打开抽屉**之前**就 `consumePendingDoc()` 取走了 `pendingDocId`
  （它要靠这个 id 决定抽屉开「总表」还是「某一份文档」）
  ⇒ `DocumentManager` 挂载时 `pendingDocId` **已是 null**
  ⇒ 它那两个 effect（高亮定位 / 开预览）**从不执行**。
- ⇒ `openPreviewAfterJump` 变成**只写不读**的通道：`ChatWindow` 写它，没人读它
  ⇒ 它永久停在 `true` ⇒ 而 `navigation.ts` 的文件头自己就写着这条纪律：
  「它只有监听方、没有派发方，是个只进不出的通道」。

### 1.2 D5 为什么「权限 Modal 保留模态」——刻意区分

| 场景 | 形态 | 理由 |
|---|---|---|
| 文档**预览**（看一眼内容） | **内联** | 抽屉里再套一层 = 框里套框；ESC 与遮罩互相抢 |
| 文档**权限编辑**（要做决定） | **模态** | 它要用户**做决定**（改密级/改归属）⇒ 模态是对的；打断是有意义的 |

⇒ 两者不是同一条规则 ⇒ 记录理由，避免下一批有人"顺手统一"。

---

## 2. 本批的改动（产品 · 只动前端，不动后端契约）

### 2.1 抽屉**外壳**契约（4 个外壳统一）

| 文件 | 改动 |
|---|---|
| `components/AppDrawer.tsx` | 关闭时**不卸载**（`open={!!kind}` 取代 `if (!kind) return null`）⇒ 恢复退出动画；`mask={false}`；`autoFocus={false}`；接 `useDrawerEscape` |
| `components/TraceRunDrawer.tsx` | `width="min(720px, 100vw)"` + `mask={false}` + `autoFocus={false}`；接 `useDrawerEscape` |
| `components/ExtensionManager.tsx` | `width="min(560px, 100vw)"` + `mask={false}` + `autoFocus={false}`；接 `useDrawerEscape` |
| `components/GraphView.tsx` | `width="min(400px, 100vw)"` + `mask={false}` + `autoFocus={false}`；接 `useDrawerEscape` |
| **`hooks/useDrawerEscape.ts`（新建）** | ⭐⭐⭐ ESC 兜底 —— 见 §2.4 |

⭐ **规则从注释搬进代码**：此前「抽屉一律非模态」只活在 `AppDrawer.tsx` 的注释里，
另三个外壳**都带遮罩** ⇒ 现在由**一条统一守卫**扫全仓每一个 `<Drawer>` 外壳。

### 2.4 ⭐⭐⭐ D4 的**代价**：不抢焦点 ⇒ ESC 收不到 ⇒ 必须自己兜（`useDrawerEscape`）

- ⭐⭐⭐ **这不是假设，是本批浏览器级回归当场抓到的回归**：
  8-W 给所有外壳加了 `autoFocus={false}`（非模态面板不该把用户的位置拽走），
  而 rc-drawer 的 ESC 处理挂在**面板**的 `onKeyDown` 上
  （`rc-drawer/es/DrawerPopup.js` 的 `onPanelKeyDown`），
  **只有** `autoFocus` 才会把焦点移进面板 ⇒
  焦点留在抽屉外 ⇒ **ESC 的按键到不了面板** ⇒ **ESC 关不掉抽屉**。
- 症状（`extensions.spec.ts`）：「点检测 → 抽屉列出可用工具 → 按 ESC → 抽屉还在」。
- ⭐⭐⭐ 修法 = **一个共用 hook**（`frontend/src/hooks/useDrawerEscape.ts`）：
  焦点在抽屉**外**时，由它在 `document` 上兜住 ESC；
  焦点在抽屉**内**时**不插手**（交给 rc-drawer 自己处理，它会 `stopPropagation`），
  免得关两次；焦点在**模态框 / 下拉**里时也不碰（用户正在做决定）。
- ⭐⭐ 「规则只写一处」的又一处：4 个外壳都用它 ⇒ 由 `drawerFamily.test.tsx`
  扫**每个**外壳都接了兜底（静态）+ 一条**行为级**用例（焦点在抽屉外按 ESC ⇒ 真的关掉了）。
  ⇒ 两条新守卫都已**自证能红**（临时摘掉兜底 ⇒ 两条同时红，红因各自点名）。

### 2.2 抽屉**内容**诚实性

- ⭐⭐⭐ **D3**：`stores/office.ts::selectEmployee` —— 切到**另一个人**时先清 `detail`
  （只在真换人时清 ⇒ 点同一个人不闪骨架）。
- ⭐⭐⭐ **D8**：`components/DocumentPermissionModal.tsx`
  - 团队列表失败 ⇒ `teamsError` 三态（**取不到 ≠ 没有**）+ **禁用**下拉 + 显式提示；
  - 表单**不预选** `team_default`；
  - 保存时用户没选团队 ⇒ **不传** `team_id`（后端语义：缺席 = 不改；`''` = 400）。
- ⭐⭐⭐ **D9**：`stores/navigation.ts`
  - **删掉** `openPreviewAfterJump` 字段 + `consumeOpenPreview()` + `jumpToDocument` 第三参；
  - `ChatWindow` 的两个调用点同步；
  - `App.tsx::navigate()` **总是**取走 `pendingDocId`（此前只在 `v === 'docs'` 时取
    ⇒ 一次「跳到非 docs 视图」的定位请求会把 docId 留在 store 里，
    下次打开文档抽屉时**打开了错的文档**）。
  - `components/DocumentManager.tsx`：删掉两套死机制（高亮 effect / 预览 effect）
    + 对应的 `doc-row-highlight` CSS。
- ⭐⭐ **D5**：`components/DocumentManager.tsx` 总表预览改 **inline**
  （自带**文件名**标题行 + 「关闭预览」按钮 ⇒ 内联模式自己不画标题，不补就认不出是哪份）。

### 2.3 死代码删除

- ⭐⭐ `components/OfficeEmployeeDrawer.tsx` 的**默认导出外壳**（自带 `<Drawer>`）删除
  —— 生产**零引用**；它是全仓第 5 个抽屉外壳却不带 `mask={false}`
  ⇒ 留着会让「抽屉家族」这条规则**没法守**（要么给它开例外，要么它就破例）。
  ⇒ `OfficeEmployeeDetailBody`（具名导出）保留，AppDrawer 改用它。

---

## 3. 本批的守卫

### 3.1 前端 vitest（4 个新文件 / 26 条）

| 文件 | 条数 | 守什么 |
|---|---|---|
| `tests/drawerFamily.test.tsx` | **7** | 抽屉家族**统一契约**：全仓 `<Drawer>` 外壳扫描（剥注释 + 括号配平）⇒ 每个都 `mask={false}` + `autoFocus={false}` + 宽度 `min(x, 100vw)`；**数量闸门 ≥ 4**（防「整段删掉」骗过扫描）；扫描器自检；渲染级「页面上没有遮罩」 |
| `tests/drawerContent.test.tsx` | **9** | **D3** 换人不留旧数据（store 层 + 效果层各一组）；**D5** 预览内联（无 `.ant-modal`）+ 自带文件名 + 关得掉；**D9** 跳转载荷带那一份文档 + 抽屉里认得出是哪一份 + 死通道不许复活 |
| `tests/documentTeams.test.tsx` | **7** | **D8**：403 ⇒ 下拉禁用 + 说得出为什么 + 不许说「没有团队」；保存请求**没有** `team_id`；不预选 `team_default`；已有归属时带上的是那个归属 |
| `tests/e2eRaceHygiene.test.ts` | **3** | e2e 竞态卫生：每一处「读一次」必须落在 `expect.poll` 回调里，或显式 `// e2e-allow:` 认账；**数量闸门**（`expect.poll` 调用数 ≥ 30，防成果倒退） |

### 3.2 浏览器级（1 个新文件 / 5 条）

`frontend/e2e/drawerContract.spec.ts`：

- ⭐⭐⭐ 抽屉开着时左栏照样能点（遮罩不挡路）+ 页面上**没有**遮罩这一层；
- ⭐⭐⭐ 窄视口（420×780）下抽屉完整落在视口内（宽度不许写死 px）；
- ⭐⭐⭐ 点 X 之后抽屉是**滑出去**的（`page.evaluate` 里同步点 + 同步数 ⇒ **不依赖任何等待时长**）；
- ⭐⭐⭐ 抽屉开着时点**另一个**工位 ⇒ 抽屉里不能还是上一个人。

### 3.3 后端守卫（1 个文件改写 · 16 条）

`backend/tests/test_entry_outcome_guard.py` 的两条判据**改写**（不是放宽，是改准）：

| 旧判据 | 新判据 |
|---|---|
| 「每个 `jumpToDocument` 必须带第三个参数 `true`」 | 「必须带**文档 id**（且**不许**再有第三个预览参数）」 |
| 「DocumentManager 必须消费预览请求并 `setPreviewDoc`」 | 「死通道必须**消失** + 预览必须**内联**」（肯定式 + 否定式各一） |

⭐⭐⭐ **改写时踩到并修掉的一个真问题**：否定式源码判据
（「源码里不许再出现 `openPreviewAfterJump`」）**命中了 8-W 自己写的那条注释**
⇒ 假红 ⇒ 判据必须先**剥注释**（与 §121 同款纪律）。

---

## 4. e2e 竞态清扫（42 处「读一次就判」）

### 4.1 为什么要清

```ts
const text = (await loc.innerText()) || ''
expect(text).toContain('…')      // ← 读一次就判
```

那个值常常是**异步**才到位的（KPI 数字 / 分组计数 / 页签计数 / 面板正文 / 详情文件名）。
⇒ 负载一重，它读到的是**中间态** ⇒ **假红**。
⭐ 症状极具欺骗性：它看起来像「界面显示了错的数」，而真因是「断言早了一拍」。

### 4.2 怎么清的（**不搞一刀切**）

⭐ **口径必须能复算**（本批实测数字）：

| 量 | 数 |
|---|---|
| 清理**前**「读一次」出现处（`innerText`/`textContent`/`innerHTML`） | **42** |
| 清理**后**仍存在 | **22** = **15**（落在 `expect.poll` 回调内 ⇒ 天然会重试） + **7**（行内 `// e2e-allow:` 认账） |
| 清理**后彻底消失**（改成 `toContainText` / `toHaveText` / `not.toBeEmpty` 等**自带重试**的断言 ⇒ 连读都没了） | **20** |
| 清理后 `expect.poll(` 调用数（数量闸门的下限取 **30**） | **31** |

| 用途 | 处置 |
|---|---|
| 用于**断言**「某个异步到位的值」 | 改成会**重试**的断言（`expect.poll` / `toContainText` / `toHaveText` / `not.toBeEmpty`） |
| 用于**提取**一个 token（密码、id）或取**基线快照** | 保留读取 + 行内 `// e2e-allow: <理由>` 认账 |

⭐ **判据不靠"清单"靠"标记"**：白名单写在**代码行内**（`// e2e-allow:`），
不会因为文件改行而失效 ⇒ `tests/e2eRaceHygiene.test.ts` 直接扫标记。

⭐⭐⭐ **清扫时抓到的一个真问题（由 `tsc` 抓到，不是由用例抓到）**：
把「读一次就判」改成会重试的断言时，那句 `const rowText = (await row.innerText())`
**整段被删了**，而**后面几行还在用 `rowText`** ⇒ 悬空引用
⇒ `npx tsc -p tsconfig.tests.json --noEmit` **EXIT=2**，点名 3 个文件
（`actionBusAudit.spec.ts` / `promiseHonesty.spec.ts` / `shell.spec.ts`）。
⇒ **教训**：e2e 的断言改写**必须过一遍 tsc** ——
用例跑不起来时，**类型检查**比它先说真话。
（处置见 §4.3 第 3 条。）

### 4.3 顺带抓到的三个真缺陷（清扫时暴露）

1. ⭐⭐ **`documents.spec.ts` 的 before/after 比对**：切可见性开关后**立刻**读预览文本
   ⇒ React 还没重渲染 ⇒ 读到旧文本 ⇒ **假红**（「预览没变化」）。
   ⇒ 改成 `expect.poll(...).not.toBe(before)`。
2. ⭐⭐ **`documents.spec.ts` 的删除确认框**：点删除后**立刻**读确认框文本
   ⇒ 确认框是**点击之后才渲染**的 ⇒ 读到空壳 ⇒ 两个入口的描述「不一样」⇒ **假红**。
   ⇒ 改成先等确认框可见再读。
3. ⭐⭐⭐ **清扫本身留下的悬空引用（`tsc` 抓到）**：把「读一次就判」改成会重试的断言时，
   `const rowText = (await row.innerText())` 整段被删，而**后面几行还在用 `rowText`**
   ⇒ `tsc -p tsconfig.tests.json` **EXIT=2**，点名 3 个文件
   （`actionBusAudit.spec.ts` / `promiseHonesty.spec.ts` / `shell.spec.ts`）。
   ⇒ 处置：① 断言型的一律改成**自带重试**的断言（不再需要那个变量）；
   ② 仍需要取值的（如 `shell.spec.ts` 的建议词文案）用 `expect.poll` **取出来**，
   而不是读一次；③ **否定式断言排在肯定式之后**（先等定，再否定）。
   ⇒ 顺带一条：`actionBusAudit.spec.ts` 里「风险档/结局不许摊裸英文枚举」那一对，
   原本是「读一次整行文本 → 既要含中文、又要不含英文」——
   改成会重试的断言后必须**先肯定后否定**，否则否定式在文本还没渲染时**空跑通过**。

### 4.4 ⭐⭐⭐ 浏览器级首轮跑出来的 **4 类红** —— 每一类都不是同一种病

⚠️ 首轮 6 片：**189 条 ⇒ 186 passed / 3 skipped / 4 failed**（4 条红分布在 3 片）。
⭐⭐⭐ **这 4 条红的病根完全不同** ⇒ 「红了就改」会改错东西。分诊如下：

| # | 红在 | 红因 | 分类 | 处置 |
|---|---|---|---|---|
| ① | `drawerContract.spec.ts` 5 条 | **我自己写的 spec 漏了 `test.use({ storageState })`** ⇒ 页面停在登录页 ⇒ 左栏压根不渲染 | **测试自身缺陷** | 补登录态 |
| ② | `shell.spec.ts` 1 条 | 竞态清扫把「取建议词文案」挪到了**点击之后** ⇒ 点下去视图切到 chat，主管首页被**卸载** ⇒ 再读那张卡片只读到**空串** | **改写改变了读取时机**（比 ① 更隐蔽） | 取文案挪回**点击之前**（`expect.poll` 取到手再点） |
| ③ | `extensions.spec.ts` 1 条 | **产品回归**：`autoFocus={false}` ⇒ 焦点不在面板 ⇒ rc-drawer 收不到 ESC ⇒ **ESC 关不掉抽屉** | **产品缺陷（8-W 自己引入的）** | `useDrawerEscape` 兜底（§2.4） |
| ④ | `fetchState.spec.ts` 1 条 | **判据写错了**：整页 `not.toContainText('暂无数据')` ⇒ antd `<Empty>` 的 SVG 里带 `<title>暂无数据</title>` ⇒ 左栏两个**合法**空态也会被误抓 | **判据本身歧义** | 断言**限定到画布**（`.view-enter`） |
| ⑤ | `entryOutcome.spec.ts` 1 条 | `worker process exited unexpectedly (code=3221226505)` = `0xC0000409` ⇒ 本机空闲内存仅 **549MB** ⇒ Windows fail-fast | **环境故障**（不是产品） | 换端口复跑确认 |
| ⑥ | `drawerContract.spec.ts` 窄视口 1 条 | **我的 poll 判据不区分"滑入动画中间帧"与"落位"**：判据是「x ≥ 0」，而动画期间 x 从视口宽往 0 走 ⇒ **一开始就成立** ⇒ 量到中间帧 ⇒ 右边缘还在视口外 ⇒ **假红** | **判据的时间尺度错** | 判据改成**落位后才成立**的那条（右边缘回到视口内） |
| ⑦ | `drawerContract.spec.ts` 换人 1 条 | **我的否定断言扫了整个抽屉**：抽屉里**合法地**出现着别的员工的名字（「可转交：IT 服务台 · HR 助理 · **财务专员** · …」）⇒ 把**名单里**的名字误判成"上一个人的数据还在" | **判据的作用域错** | 否定断言只盯**这个人**的名字（新增稳定锚点 `employee-detail-name`） |

⭐⭐⭐ **第 ⑥⑦ 条是同一件事的两面**：**断言要盯住「它要说的那件事」，而不是「那一大片区域」**。
⇒ 时间上：**判据必须在被测状态真正成立之后才成立**（否则量到中间帧）；
⇒ 空间上：**否定断言的作用域要收窄到被测对象**（否则旁边的合法内容会误伤）。
⇒ 这两条都不是产品缺陷，是**新写的断言自己没写准** —— 而这恰恰说明
「新写的浏览器级用例**必须先自证能红**」这条纪律不可省。

⭐⭐⭐ **第 ④ 条是本批最值钱的一条判据级发现**：
antd 的 `<Empty>` 组件把 `<title>{locale.description}</title>` 画进 SVG
（`antd/es/empty/simple.js`），而 `zh_CN` 的 `locale.description` 就是**「暂无数据」**
⇒ **页面上任何一个 `<Empty>` 都会把「暂无数据」塞进 `textContent`**
⇒ 查整页的 `not.toContainText('暂无数据')` 守的其实是
「**页面上一个 Empty 都没有**」，而不是「那个表格的失败没被渲染成空态」
⇒ 它在**任何一个**有合法空态的页面上都会假红。
⇒ 泛化：**断言「页面上没有某句话」之前，先问「这句话会不会由别处的组件产生」** ——
antd 的 `<Empty>` 就是一个「到处都在产生同一句话」的组件。

---

## 5. 变异（8-W 共 11 条，注册表 900 → 909）

| # | 变异 | 守它的守卫 |
|---|---|---|
| ① | 抽屉外壳去掉遮罩 | `drawerFamily.test.tsx` |
| ② | 抽屉宽度写死像素 | `drawerFamily.test.tsx` |
| ③ | 抽屉抢焦点 | `drawerFamily.test.tsx` |
| ④ | 换人不清旧详情 | `drawerContent.test.tsx` |
| ⑤ | 引用来源不带文档 id | `drawerContent.test.tsx` + `moduleDeepLink.test.ts` |
| ⑥ | 引用来源跳转不带文档 id（ChatWindow 侧） | `test_entry_outcome_guard.py` |
| ⑦ | 保存时静默改写文档归属 | `documentTeams.test.tsx` |
| ⑧ | 表单预选默认团队 | `documentTeams.test.tsx` |
| ⑨ | 团队列表取不到被吞成空 | `documentTeams.test.tsx` |
| ⑩ | 文档预览又套回 Modal | `drawerContent.test.tsx` |
| ⑪ | **抽屉的 ESC 兜底被摘掉**（ESC 关不掉抽屉） | `drawerFamily.test.tsx` |

### 5.1 ⭐⭐⭐ 本批实测踩到的一条纪律：**变异必须落在守卫真的依赖的那段代码上**

第 ⑤ 条第一版把变异放在 `App.tsx::navigate()` 的
`const docId = useNavigationStore.getState().consumePendingDoc()`
⇒ **变异后仍绿** ⇒ 而真相是：**前端守卫是直接调 nav store + `resolveNavigation` 的**，
压根没经过 `App.tsx` ⇒ 那条变异是**无效变异**（它证明不了任何东西）。
⇒ 改到 `shell/navigation.ts` 的**载荷计算**上（那里才是「抽屉开哪一份」的唯一决定点）
⇒ 才真正变红。

> **「锚点命中 1 次」≠「守卫覆盖」** —— 这是 §122 的同族，但更隐蔽：
> 锚点命中只说明「文件被改了」，不说明「守卫依赖这段代码」。

### 5.2 两条 8-R 变异因**通道被删**而下线（不是失效，是对象不存在了）

`[8-R] 引用来源跳转不请求开预览` / `[8-R] 消费了预览请求却不打开预览`
⇒ 它们守的是 `openPreviewAfterJump` 那条通道 ⇒ 8-W 把通道**删了**
⇒ 这两条的**被守对象已不存在** ⇒ 下线（不是"锚点漂移"，是"东西没了"）。
⇒ 它们的**替代**是 8-W 的第 ⑤ / ⑥ 条 + `test_entry_outcome_guard.py` 的两条新自检。

⭐ `--check-anchors` 在这一轮**当场抓到**了这两条下线（8-W 改产品 ⇒ 既有锚点静默失效）
⇒ 证明「每轮改产品后必须跑 `--check-anchors`」这条纪律是**有效的**。

---

## 6. 已知边界（如实登记，本批**不做**）

| 边界 | 为什么本批不做 |
|---|---|
| rc-drawer 硬编码 `aria-modal="true"` 与 Tab 哨兵陷阱 | antd 层**无 prop 可关** ⇒ 读屏软件仍会播报「对话框」。⇒ 只能靠**不抢焦点**（`autoFocus={false}`）降低伤害；本批已把它的**副作用**（ESC 失效）用 `useDrawerEscape` 补上 |
| GraphView 的节点详情仍是**嵌套抽屉** | 收进全局 store 会**顶掉**图谱抽屉本身（全局抽屉只有一个 kind）⇒ 要彻底消掉得改成内联面板（UI 改造），而该路径当前**零 e2e 覆盖** |
| 两个抽屉绕过全局 drawer store（D6） | 改走 drawer store 需拆两个内容组件 = 大改造，且 trace / 扩展检测两条路径无 e2e 覆盖 ⇒ 风险 > 收益 |
| 引用来源跳转的**浏览器级**用例 | 本机 bge-m3 权重读不出 ⇒ 后端永不下发 `sources` ⇒ 引用来源面板**根本不渲染** ⇒ 该条只能由前端守卫覆盖 |
| 本批的 4 个新守卫文件**未登记进「用例级覆盖矩阵」** | 矩阵守则要求"文件里每个 `it()` 都要有一条**专属**变异" ⇒ 4 个文件共 28 条 ⇒ 要补 28 条专属变异（本批只补了 11 条**按性质**的）。⇒ 与 8-T 登记的缺口同族，**如实登记**而不假装已覆盖 |
| 三个 antd `<Empty>` 组件在左栏/画布上**同时**出现默认插图与自定义空态 | antd `<Empty>` 的 SVG 自带 `<title>暂无数据</title>` ⇒ 它进入 `textContent` ⇒ 整页断言天然歧义（本批已把断言限定到画布，但**组件本身**仍会产出那句话） |

---

## 7. 附录 A · 本批收官实测数字

（见 §7.1，由本批回归当场实测填入）

### 7.1 收官数字

<!-- APPENDIX-A:BEGIN -->
### A.1 静态检查

| 项 | 结果 | 对比 8-V |
|---|---|---|
| ruff（`app/ tests/ scripts/`） | **All checks passed!** | 同 |
| 后端全量 pytest | **3360 passed / 0 failed / 5 skipped**（1253.99s ≈ 20:53） | 3358 ⇒ **+2**（本批后端守卫是**改写**不是纯新增 ⇒ 增量不能简单相加） |
| `npx tsc --noEmit`（主工程） | **EXIT=0** | 同 |
| `npx tsc -p tsconfig.tests.json --noEmit`（含 e2e） | **EXIT=0** | 同 |
| CI 预算核对（`ci_timeout_budget.py check`） | ✅ **entries 909 / 6 片 / 自洽**；最慢片 模型口径 422 分钟、实测口径 231 分钟 vs 上限 360 | entries 900 ⇒ **+9**（+11 新增 / −2 下线） |
| 变异注册表 | **909 条**；`--check-anchors` ✅ **909 条锚点全部恰好命中 1 次** | 900 ⇒ +9 |
| 变异实跑（`--only='[8-W]'`） | ✅ **11/11 全部变红**，红因逐条点名；基线 48.2s / 变异 203.4s / 每条 18.49s / 整轮 4.2 分钟 | 8-V 是 8/8 |

### A.2 单元层（vitest）

| 项 | 结果 | 对比 8-V |
|---|---|---|
| 前端全量 vitest | **85 文件 / 803 passed / 0 failed**（178.07s） | 81 文件 / 775 ⇒ **+4 文件 / +28 条** |
| ⭐ 本批新增守卫 | `drawerFamily.test.tsx` **9** + `drawerContent.test.tsx` **9** + `documentTeams.test.tsx` **7** + `e2eRaceHygiene.test.ts` **3** = **28 条** | — |
| ⭐ 改强的既有守卫 | `appDrawer.test.tsx`：「没有抽屉时不渲染任何东西」那条由**空判据**（`container.querySelector` 对 portal 恒为 null）改成**查整个 `document`** + 抽屉 testid 前缀；**已自证能红**（把夹具改成"抽屉开着" ⇒ 红，红因 `expected 1 to be +0`） | — |
| 后端守卫 | `backend/tests/test_entry_outcome_guard.py` **16 passed**（两条判据改写 + 4 条反向自检） | — |

### A.3 浏览器级（6 片 · 190 条）

| 片 | specs | 结果 |
|---|---|---|
| 1 | shell / views / taskflow / sidebarCount | **34 / 34** ✅ |
| 2 | office / workforce / workspace / approvals / observability | **34 / 34** ✅ |
| 3 | documents / docs / graph / identity / displayNames / hitl | **32 / 32** ✅ |
| 4 | admin / extensions / permissions / permissionVisibility / rolePermissions / actionBusAudit | 首跑 **16 passed + 17 failed**（16 条 `ERR_CONNECTION_REFUSED` ⇒ vite 中途挂）⇒ **换端口 19250/13350 复跑 33 / 33 全绿** ✅ |
| 5 | chat / chatDegraded / conversations / conversationSearch / countSemantics / entryOutcome / dashboard / dagCanvas | **31 passed / 3 skipped**（3 个 skip = 「需要检索」档，本机 bge-m3 权重读不出 ⇒ 按设计跳过） |
| 6 | fetchState / numberTruth / pendingBanner / promiseHonesty / conversationLifecycle / **drawerContract** | 首跑 **21 passed + 2 failed**（我自己写的两条断言写歪了）⇒ **换端口 19251/13351 复跑 23 / 23 全绿** ✅ |

**合计：190 条 ⇒ 187 passed / 3 skipped / 0 failed。**

⚠️ **首轮那 4 条红的定性必须写清楚（不能只报"复跑就绿"）**：
它们的**病根各不相同** —— ① 我自己写的 spec 漏了 `storageState`；
② 竞态清扫把"取建议词文案"挪到了**点击之后**（元素已被卸载）；
③ **8-W 自己引入的产品回归**（`autoFocus={false}` ⇒ ESC 关不掉抽屉）；
④ **判据本身歧义**（整页 `not.toContainText('暂无数据')` 被 antd `<Empty>` 的 SVG `<title>` 误伤）。
另有一条 `0xC0000409`（本机空闲内存仅 549MB ⇒ Windows fail-fast）是**环境故障**。
⇒ 详见 §4.4 的分诊表。
<!-- APPENDIX-A:END -->

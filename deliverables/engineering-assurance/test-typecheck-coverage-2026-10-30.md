# 用例目录的类型检查覆盖 · 批次 8-J：守门人自己也要被检查

> 日期：2026-10-30
> 目标：**测试基建**（`frontend/e2e/` + `frontend/tests/` + 构建/测试配置）
> 性质：**守门人自己写错了，却没有任何东西会报错**
> 规格：`specs/test-typecheck-coverage-spec.md`
> 选题：问卷 60 秒超时**自动选中推荐项**（非用户确认，用户随时可改）

---

## 0. TL;DR

> 根 `tsconfig.json` 的 `include` 只有 `["src"]`
> ⇒ **97 个用例文件**（`e2e/` 30 个 `.ts` + `tests/` 67 个 `.ts/.tsx`）**从无类型检查**
> ⇒ 用例里把 API 用错、把字段名拼错、把 mock 形状搞错 —— **没有任何东西会报错**。

- 接入类型检查后**当场报错**：**23 条**类型错误（12 个文件）。
- ⭐ 揪出 **3 个真缺陷**（G-10 / G-11 / G-12），均已修复。
- 新增 **5 条守卫**，并用探针**逐条证明它们能红**（3/3）。

---

## 1. 调查（实测，不是推理）

| 事实 | 实测值 |
|---|---|
| 根 `tsconfig.json` 的 `include` | `["src"]` |
| `e2e/` 下的 `.ts` 文件数 | **30** |
| `tests/` 下的 `.ts`/`.tsx` 文件数 | **67** |
| `@types/node` 是否在依赖里 | **没有**（`node:fs` / `node:path` 全无类型） |
| CI 的类型检查步骤 | 只有 `npx tsc --noEmit`（⇒ 只管 `src`） |
| ⭐ 接入类型检查后**当场报错**的类型错误 | **23 条**（12 个文件） |

### 1.1 ⭐ 为什么类型错误是**隐形**的

| | 语法错误 | **类型错误** |
|---|---|---|
| vitest / playwright 跑起来 | ✅ 会红 | ⭐ **不会红** |
| 后果 | 立刻发现 | 断言**静默通过**或**静默不生效** |

⇒ esbuild 只做**转译**、不做类型检查。
⇒ 本项目的用例是**守门人**（产品缺陷靠它们暴露）⇒ **守门人自己写错 ⇒ 没人知道**。

---

## 2. 修法

### 2.1 拆成**两个** tsconfig（不是一个）

| 文件 | 管什么 | 谁在用 |
|---|---|---|
| `tsconfig.json`（根） | **产品代码** `src` | `npm run build`（`tsc && vite build`） |
| `tsconfig.tests.json`（新） | **用例与测试基建**：`e2e/` + `tests/` + `playwright/vitest/vite.config.ts` | `npm run typecheck:tests` + CI |

⚠️ **不能**把根 `include` 直接改成 `["src", "e2e", "tests"]`
⇒ 那样**构建会被测试拖住**（用例的类型错了 ⇒ 产品发不出去）⇒ 守卫里专门钉了这一条。

### 2.2 依赖与入口

- `@types/node@^20`（对齐 CI 的 `node-version: "20"`；本机 Node 24 但 CI 才是权威）。
- `package.json`：`typecheck`（聚合）/ `typecheck:src` / `typecheck:tests`。
- CI 的类型检查步骤跑**两条**（原来是**一条**）：

```yaml
- name: TypeScript type check (src + e2e/tests)
  working-directory: frontend
  run: |
    npx tsc --noEmit
    npx tsc -p tsconfig.tests.json --noEmit
```

### 2.3 `tsconfig.tests.json` 的两个关键开关

- `"types": ["node", "vitest/globals"]`
  —— `node` 给 `node:fs`/`node:path`；
  `vitest/globals` 给 `globals: true` 下那些**不 import** `describe/it/expect` 的测试文件。
- `"allowJs": true` —— `tests/tokensGenSync.test.ts` 直接 import `scripts/gen-tokens.mjs`
  （没有它 ⇒ TS7016「找不到该模块的声明文件」）；⚠️ `checkJs` 保持 false。

---

## 3. 三个真缺陷

### 3.1 ⭐⭐⭐ G-10 · `expect.poll` 的**失败消息被静默丢弃**（7 处）

Playwright 的签名（`node_modules/playwright/types/test.d.ts`）：

```ts
poll: <T = unknown>(actual: () => T | Promise<T>,
                     messageOrOptions?: string | { message?: string, timeout?: number, intervals?: number[] })
  => PollMatchers<...>
```

⇒ **只收 2 个参数**。而 7 处写成：

```ts
expect.poll(fn, { timeout: 180_000, intervals: [2000] }, '180 秒内没有拿到任何回答')
//             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^  ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
//             第 2 个参数                         第 3 个参数 —— **被丢弃**
```

⇒ 后果：这些断言**失败时**，输出里**从来没有出现过**那句中文说明
⇒ 排查时只剩一句 `expect.poll timed out`。

**分布**：`chat.spec.ts` ×3、`chatDegraded.spec.ts` ×1、`hitl.spec.ts` ×3。
**修法**：把消息放进选项对象的 `message` 字段（Playwright 明确支持）。

### 3.2 ⭐⭐ G-11 · `ProbeDocument` 漏声明后端**真实返回**的 `type` 字段

- 后端文档记录**确实带 `type`** —— `backend/app/api/documents.py`：
  `file_type = doc.get("type", "")` + `_CONTENT_TYPES` 映射；
- 而 `e2e/api.ts` 的 `ProbeDocument` 接口**没声明**它
  ⇒ 用例里 `doc.type.toUpperCase()` 靠 **duck typing** 侥幸能跑
  ⇒ 后端一改字段名 ⇒ 用例**在运行时炸**，而不是编译期报红。

### 3.3 ⭐⭐ G-12 · `officeFullscreen.test.tsx` 的详情 mock **形状完全错了**

- 真实 API 返回**扁平**的 `OfficeEmployeeDetail`
  （`{employee_id, work_state, recent_tasks, actions, duties, degraded, …}`）；
- 而那条用例的 mock 返回**嵌套壳**：`{ employee: {...}, tasks: [], actions: [], duties: [], handoff_targets: [] }`
  ⇒ 组件读 `detail.recent_tasks.length`（`OfficeEmployeeDrawer.tsx:217`）会直接 **TypeError**；
  ⇒ `detail.work_state` 也会是 undefined ⇒ 抽屉画成「状态未知」。
- ⭐ **为什么一直没炸**：那条用例**只测沉浸层**，**从不打开抽屉** ⇒ 这个 mock 从未被调用
  ⇒ **错得很安全** ⇒ 一旦有人在那条用例里点工位，就是一个看不懂的崩溃。

**修法**：mock 改成按 `OfficeEmployeeDetail` 完整返回（编译器盯着字段名）。

---

## 4. 守卫（5 条，`frontend/tests/typecheckScope.test.ts`）

| # | 守卫 | 钉的性质 |
|---|---|---|
| 1 | ⭐⭐⭐ `tsconfig.tests.json` 真的把 `e2e/` 与 `tests/` 拉进编译程序 | 用 **TS 官方解析器**（`parseJsonConfigFileContent`）解出**真实文件列表** ⇒ 断言文件在里面 |
| 2 | ⭐⭐ 三个构建/测试配置也在检查范围内 | `playwright/vitest/vite.config.ts` 是测试基建的一部分 |
| 3 | ⭐⭐ 根 tsconfig **不许**把 `e2e`/`tests` 塞进去 | 否则**构建会被测试拖住** |
| 4 | ⭐⭐⭐ `package.json` 有 `typecheck:tests` 入口 | 否则没人跑得起来 |
| 5 | ⭐⭐⭐ CI **真的跑它** | 配置对了但 CI 不跑 ⇒ 覆盖等于零 |

⭐ **第 1 条为什么不写死字符串**：手写一份「include 应该有 e2e」的断言只能证明**文本**没变，
证明不了**编译器真会把这些文件拉进程序** ⇒ 这里走 TS 自己的解析路径 ⇒ 不是"断言自己"。

### 4.1 ⭐⭐⭐ 「守卫能红」的自证 —— 而且探针**揪出了守卫自己太弱**

自证探针（施加"破坏覆盖"的变异 → 跑守卫 → 读 **vitest 的 JSON reporter** → 字节级还原）：

| 变异 | 结果 |
|---|---|
| 把 `e2e/` 从 `include` 里摘掉 | ✅ 目标用例变红 |
| 删掉 `package.json` 的 `typecheck:tests` 入口 | ✅ 目标用例变红 |
| 把 CI 里**真正那条命令**换掉 | ⭐ **没红** ⇒ 守卫太弱 |

第三条的真相：第一版守卫是 `ci.yml.includes('tsconfig.tests.json')`
⇒ 而我在 ci.yml 里写的**说明注释**里也有这个字符串
⇒ **grep 整个文件**把注释当成了证据 ⇒ 命令被换坏，守卫照样绿。

⇒ **修法**：只看**非注释的可执行行**：

```ts
const executed = ci.split(/\r?\n/).map(l => l.trim())
  .filter(l => l.length > 0 && !l.startsWith('#'))
expect(executed.some(l => l.includes('tsconfig.tests.json'))).toBe(true)
```

⇒ 改完 **3/3 逐条变红**。

⚠️ 探针自己也栽了一次（第一版锚点：`"e2e",` 命中了文件头**注释**里那句；
`package.json` 是 **CRLF** ⇒ 带 `\n` 的锚点一个都匹配不上）⇒ 又一次印证
**「我的工具瞎了」与「被测对象没报」长得很像** ⇒ 归因前先分清是哪一层。

---

## 5. ✅ 收官验证

| 检查 | 结果 |
|---|---|
| ⭐ **类型检查（用例目录）** `npx tsc -p tsconfig.tests.json --noEmit` | ✅ **0 错**（接入前 **23 错**） |
| **类型检查（产品代码）** `npx tsc --noEmit` | ✅ **exit 0** |
| **浏览器级全量**（Playwright，真浏览器 + 隔离后端 + 假 LLM） | ✅ **137 passed / 2 skipped（139 条）** —— 分片 ①45+2skip(4.5m) ②48(3.1m) ③44(2.7m) |
| **前端单测**全量 vitest | ✅ **67 文件 / 606 用例**（8-I 是 66 文件 / 601 ⇒ **+1 文件 / +5 条**） |
| ⭐ **新守卫的"能红"自证** | ✅ **3/3 逐条实跑**（结构化 reporter 判红，见 §4.1） |
| **后端全量** pytest | ✅ **3165 passed / 0 failed / 5 skipped** |
| 后端 `ruff check app/ tests/ scripts/` | ✅ **All checks passed**（8-J 没动后端代码） |
| **CI 接入** | ✅ `ci.yml` 的 `test-frontend` job 跑**两条**类型检查（YAML 已解析验证） |

⚠️ **skip 数不变（2 条浏览器级）** —— 那是 `chat.spec.ts` 的「需要检索」档，
本机 bge-m3 权重读不出来 + 空闲内存 < 6GB 门槛 ⇒ **环境事实，不是缺陷**。

### 5.1 ⚠️ 分片 2 首轮红了 **14 条** —— 查清是**环境红**，不是产品红

首轮分片 2：**33 passed / 14 failed / 1 did not run**。14 条里 **13 条**的报错是

```
Error: page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:13172/
```

⇒ **被测的服务器没了**（vite 那个进程被杀了），不是断言不匹配。
另 2 条（`toBeVisible` 失败 / `element(s) not found`）是**级联后果** —— 页面压根没加载出来。

**定性（逐条排除，不是推理）**：

1. ⭐ **报错形态自证**：`ERR_CONNECTION_REFUSED` ⇒ 连接被拒 ⇒ **服务器进程没了**。
2. **本轮没有改 `frontend/src`** ⇒ 不可能是 HMR 中途重载 ⇒ 排除"我改坏了"。
3. **内存证据**：跑分片 2 时本机空闲内存 **1.53GB**；Windows 在内存耗尽时会
   **fail-fast 杀进程**（本项目 8-H 实测过同款：`0xC0000409`）。
4. **决定性证据**：**单独重跑分片 2 ⇒ 48 passed / 0 failed（3.1m）**。

⇒ **结论：环境把 vite 压死了，不是产品缺陷。**
⚠️ 但这一条**必须写进报告**而不是抹掉 —— 「重跑就绿了」本身是**没有信息量的**，
真正有信息量的是**上面第 2、3、4 步**（排除了产品假设、找到了机制、拿到了复现对照）。
⇒ 与 8-H 那次**同款**：同一台机器、同一个内存门槛、同一种"连接被拒"形态。

---

## 6. ⭐ 本批最有价值的收获

### 6.1 ⭐⭐⭐ 「守门人自己也要被检查」

97 个用例文件从无类型检查 ⇒ 用例写错了没人知道。
⇒ **新增一类文件 ⇒ 立刻问「它进类型检查了吗」**。

### 6.2 ⭐⭐⭐ **API 的参数个数是契约**

多传一个参数 ⇒ **不报错** ⇒ 消息被静默丢弃 ⇒ 那 7 条断言的失败说明**从未出现过**。
⇒ 「被静默忽略的第三个参数」是**最难查的一类缺陷**：不报错、有后果、无痕迹。

### 6.3 ⭐⭐⭐ **判据要落在「真正被执行的东西」上**

`grep 整个 ci.yml` 会把**注释**当证据 ⇒ 守卫绿着，而它守的东西已经坏了。
⇒ 与 §40 互补：**「守卫红了」不等于「它守的东西坏了」**；反过来
**「守卫绿了」也不等于「它还在守」** ⇒ **两边都得实测**。

### 6.4 ⭐⭐ mock 的形状必须由类型钉住

错得**很安全**的 mock（从不被调用）比错的 mock 更危险 ⇒ 因为它等着某个人碰巧用它。

---

## 7. 下一批（8-K）的选题

候选（未与用户确认）：

1. ⭐⭐ **会话搜索跨页检索** —— 搜「报销」只搜已加载的那一页（第 51 条以后搜不到）。
2. ⭐⭐ **分组为空时不渲染「其他用户」组** —— 后端给了正确的数，界面却不显示。
3. ⭐⭐ **把「计数/信号」这套口径逐个数一遍** —— 侧栏/工作台/大盘上还有别的数。
4. ⭐⭐ **把本批的"类型检查覆盖"扩到后端** —— `backend/` 有 ruff（语法+风格）但**没有类型检查**
   （`mypy`/`pyright` 一个都没上）⇒ 后端的类型错误同样是隐形的。
5. **员工列 7 工位改真正的图布局**（8-G 遗留）。
6. **审批中心：发起人显示用户名 + 审批后果原地可见**（8-F 遗留）。

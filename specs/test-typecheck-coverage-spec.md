# 规格 · 8-J：用例目录（`e2e/` + `tests/`）必须纳入类型检查

> 日期：2026-10-30
> 批次：8-J（选题由问卷 60 秒超时**自动选中推荐项** —— 非用户确认，用户随时可改）
> 性质：**守门人自己必须被检查** —— 用例写错了却没人知道，等于没有守门人

---

## 0. 一句话

根 `tsconfig.json` 的 `include` 只有 `["src"]`
⇒ **97 个用例文件**（`e2e/` 30 个 `.ts` + `tests/` 67 个 `.ts/.tsx`）**从无类型检查**
⇒ 用例里把 API 用错、把字段名拼错、把 mock 形状搞错 —— **没有任何东西会报错**。

---

## 1. 为什么这不是"洁癖"

| | 语法错误 | **类型错误** |
|---|---|---|
| vitest / playwright 跑起来 | ✅ 会红 | ⭐ **不会红** |
| 后果 | 立刻发现 | 断言**静默通过**或**静默不生效** |

⇒ esbuild 只做转译、不做类型检查 ⇒ **类型错误在运行时是隐形的**。
⇒ 本项目里"用例"是守门人（产品缺陷靠它们暴露）⇒ 守门人自己写错 ⇒ **没人知道**。

---

## 2. 调查（实测，不是推理）

| 事实 | 实测值 |
|---|---|
| 根 `tsconfig.json` 的 `include` | `["src"]` |
| `e2e/` 下的 `.ts` 文件数 | **30** |
| `tests/` 下的 `.ts`/`.tsx` 文件数 | **67** |
| `@types/node` 是否在依赖里 | **没有**（`node:fs` / `node:path` 全无类型） |
| CI 的类型检查步骤 | 只有 `npx tsc --noEmit`（⇒ 只管 `src`） |
| ⭐ 接入类型检查后**当场报错**的类型错误 | **23 条**（12 个文件） |

---

## 3. 修法

### 3.1 拆成**两个** tsconfig（不是一个）

- `tsconfig.json`（根）⇒ **产品代码** `src`（`npm run build` 走它）。
- `tsconfig.tests.json`（新）⇒ **用例与测试基建**：`e2e/` + `tests/` + 三个配置。

⚠️ **不能**把根 `include` 直接改成 `["src", "e2e", "tests"]`
⇒ 那样 `npm run build` 会依赖用例代码的类型正确 ⇒ **构建不该被测试拖住**。

### 3.2 依赖与入口

- `@types/node@^20`（对齐 CI 的 `node-version: "20"`）。
- `package.json` 三个脚本：`typecheck` / `typecheck:src` / `typecheck:tests`。
- CI 的类型检查步骤跑**两条**：`npx tsc --noEmit` + `npx tsc -p tsconfig.tests.json --noEmit`。

### 3.3 `tsconfig.tests.json` 的两个关键开关

- `"types": ["node", "vitest/globals"]` —— `node` 给 `node:fs`/`node:path`；
  `vitest/globals` 给 `globals: true` 下那些**不 import** `describe/it/expect` 的测试文件。
- `"allowJs": true` —— `tests/tokensGenSync.test.ts` 直接 import `scripts/gen-tokens.mjs`
  （没有它 ⇒ TS7016「找不到该模块的声明文件」）。
  ⚠️ `checkJs` 保持 false：`.mjs` 只作为**依赖**被推断类型。

---

## 4. 23 条类型错误 ⇒ 揪出 **3 个真缺陷**

### G-10 · `expect.poll` 的**失败消息被静默丢弃**（7 处）

Playwright 的签名是：

```ts
poll: <T>(actual: () => T | Promise<T>, messageOrOptions?: string | { message?: string; timeout?: number; intervals?: number[] }) => ...
```

⇒ **只收 2 个参数**。而 7 处写成了：

```ts
expect.poll(fn, { timeout: X, intervals: [2000] }, '等不到回答时的说明')
//             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^  ^^^^^^^^^^^^^^^^^^^^^^^
//             第 2 个参数                        第 3 个参数 —— **被丢弃**
```

⇒ 后果：这些断言**失败时**，输出里**从来没有出现过**那句中文说明
（"180 秒内没有拿到任何回答"、"切走再切回来, 对话内容不见了" …）
⇒ 排查时只剩一句干巴巴的 `expect.poll timed out`。

**修法**：把消息放进选项对象的 `message` 字段（Playwright 支持）。

### G-11 · `ProbeDocument` 漏声明后端**真实返回**的 `type` 字段

- 后端文档记录**确实带 `type`**（`backend/app/api/documents.py`：`doc.get("type", "")` + `_CONTENT_TYPES` 映射）；
- 而 `e2e/api.ts` 的 `ProbeDocument` 接口**没声明**它
  ⇒ 用例里 `doc.type.toUpperCase()` 靠 **duck typing** 侥幸能跑
  ⇒ 后端一改字段名，用例会**在运行时炸**，而不是编译期报红。

### G-12 · `officeFullscreen.test.tsx` 的详情 mock **形状完全错了**

- 真实 API 返回**扁平**的 `OfficeEmployeeDetail`（`{employee_id, work_state, recent_tasks, …}`）；
- 而那条用例的 mock 返回**嵌套壳**：`{ employee: {...}, tasks: [], actions: [], … }`
  ⇒ 组件读 `detail.recent_tasks.length`（`OfficeEmployeeDrawer.tsx:217`）会直接 **TypeError**。
- ⭐ 为什么一直没炸：那条用例**只测沉浸层**，**从不打开抽屉** ⇒ 这个 mock 从未被调用
  ⇒ **错得很安全**。⇒ 一旦有人在那条用例里点工位，就是一个看不懂的崩溃。

---

## 5. 验收

- `npx tsc --noEmit` ⇒ 0 错；`npx tsc -p tsconfig.tests.json --noEmit` ⇒ 0 错。
- 浏览器级全量（Playwright）全绿；前端 vitest 全量全绿。
- 新守卫（`frontend/tests/typecheckScope.test.ts`）**必须自证能红**（3 条变异逐条实跑）。

---

## 6. 风险与边界

- ⚠️ **`allowJs` 只为那一个 `.mjs` 依赖而开** ⇒ 若将来 `scripts/` 下新增 `.js` 并被用例 import，
  它们会**进入类型检查的程序**（但 `checkJs: false` ⇒ 不会被检查）⇒ 需要留意文件规模。
- ⚠️ **根 tsconfig 绝不许把 `e2e`/`tests` 塞进去** ⇒ 守卫里有一条专门钉这个（否则构建被测试拖住）。
- ⚠️ **CI 上必须真的跑**：配置对了但 CI 不跑 ⇒ 覆盖等于零 ⇒ 守卫里有一条专门钉 CI。
- ⚠️ **类型检查 ≠ 用例能跑**：类型过了，运行时行为仍要靠 vitest / playwright 实跑证明
  （本批的浏览器级全量就是为此）。

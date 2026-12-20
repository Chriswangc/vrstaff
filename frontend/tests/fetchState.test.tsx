/**
 * ============================================================
 * fetchState.test.ts — 「取不到」与「没有」是两件事 (批次 8-T)
 * ============================================================
 *
 * ⭐⭐ 守的性质:
 *   **界面不许把"取不到"渲染成"没有"**。
 *
 *   这条纪律在本仓库**早就有** (审批中心的 approvalsForbidden/approvalsLoadError、
 *   办公室的 unknown ≠ idle、VirtualOffice 的"不是大家都没在干活——是没取到数据"),
 *   但它**散在各处** ⇒ 有的视图做对了, 有的没做 ⇒ 同一份代码里两种口径。
 *
 * ⭐⭐⭐ 本文件守的是**规则的结构**, 不是某一句文案:
 *   1. 判定只有**一处** (fetchPhase) —— 同一规则的 N 个消费点 ⇒ 规则只写一处。
 *   2. 每个消费点**真的调用**那个判定 (不是"提到过")。
 *   3. **清单 ≠ 覆盖** —— 新长出来的空态声明必须登记, 否则守卫失明。
 *   4. 凡是渲染运行时数据的表, **必须显式接管**它的空态 (不许落回 antd 默认的
 *      「暂无数据」 —— 那正是一句关于现实的断言)。
 *   5. 错误状态**分域** (名册的失败不许把任务台也染成"取不到")。
 *
 * ⭐ 反向自检 (T9/T10): 判据必须**证明自己能红** ——
 *   把某个消费点的 fetchPhase 调用删掉 / 把判定里的 degraded 分支去掉,
 *   对应的判据必须立刻报出问题。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import {
  fetchPhase,
  countLabel,
  FETCH_NOTICE,
  UNKNOWN_COUNT_LABEL,
  NOT_FETCHED_COUNT_LABEL,
  FETCH_STATE_CONSUMERS,
  FETCH_STATE_EXEMPT_EMPTY_FILES,
  FETCH_STATE_LENGTH_GATED_FILES,
} from '../src/components/fetchState'

const SRC = join(__dirname, '..', 'src')
const BACKEND = join(__dirname, '..', '..', 'backend')

// ============================================================
// 文件扫描
// ============================================================

function allFiles(dir: string, exts: string[]): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...allFiles(full, exts))
    else if (exts.some((e) => entry.endsWith(e))) out.push(full)
  }
  return out
}

const SRC_FILES = allFiles(SRC, ['.ts', '.tsx'])

/** 相对 frontend/src 的 posix 路径。 */
function relSrc(full: string): string {
  return relative(SRC, full).split('\\').join('/')
}

/**
 * ⭐⭐⭐ 剥掉注释 (批次 8-Y, 纪律 §136)。
 *
 * 为什么必须剥: 守卫判的是**代码里有没有这个写法**, 不是"文档里提到过没有"。
 *   注释里写一句 `{employees.length > 0 && …}` 当例子, 就会被当成真代码 ⇒ 假红。
 *   (实测 8-Y: 我自己在 ChiefHome 的注释里贴了旧写法, 判据当场把它数成一处 ⇒
 *    逼着我把注释改写成不贴代码样例的写法 —— 那说明判据抓的是"提到过"。)
 *
 * ⚠️ 行注释的坑: 字符串里的 'https://…' 会被当成行注释起点 ⇒ 用 `[^:]` 前瞻避开。
 */
export function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

/**
 * 文件内容表: 相对路径 → 文本 (**已剥注释**)。
 *
 * ⚠️ 剥注释对这里的四条判据**都是改进**:
 *   注释里的 `<Empty` / `emptyText` / `fetchPhase(` / `<Table` 都不是真代码。
 */
function sourceMap(): Map<string, string> {
  const m = new Map<string, string>()
  for (const f of SRC_FILES) m.set(relSrc(f), stripComments(readFileSync(f, 'utf-8')))
  return m
}

// ============================================================
// 判据 (纯函数 —— 反向自检要能喂坏数据)
// ============================================================

/**
 * ⭐ 抽出 `<Table ...>` 的**开标签**文本 (从 `<Table` 到配对的 `>`)。
 *
 * 不能用正则粗切: 属性值里可能有 `{}`、箭头函数、字符串。
 * ⇒ 手工扫, 遇到 `{` 就跳到配对的 `}`。
 */
export function tableOpenTags(text: string): string[] {
  const out: string[] = []
  let i = 0
  while (i < text.length) {
    const at = text.indexOf('<Table', i)
    if (at < 0) break
    // 排除 <TableFoo
    const after = text[at + '<Table'.length]
    if (after && /[A-Za-z0-9_]/.test(after)) {
      i = at + 6
      continue
    }
    let j = at + '<Table'.length
    let depth = 0
    while (j < text.length) {
      const c = text[j]
      if (c === '{') depth++
      else if (c === '}') depth--
      else if (c === '>' && depth === 0) break
      j++
    }
    out.push(text.slice(at, j + 1))
    i = j + 1
  }
  return out
}

/**
 * ⭐ 取出属性 `name={...}` 的**表达式文本**。
 *
 * ⚠️ 必须用**括号配对**扫, 不能用正则:
 *   `dataSource={rows}` 是**单花括号**, 而 `dataSource={{a:1}}` 是双花括号 ——
 *   写成 `/dataSource=\{\{([^}]*)\}\}/` 会**一个都匹配不到**
 *   ⇒ 判据**全绿但什么都没守** (8-S 批次实测踩过的坑: 抽取器失明 = 判据失明)。
 */
function propExpression(tag: string, name: string): string | null {
  const at = tag.indexOf(`${name}=`)
  if (at < 0) return null
  let j = at + name.length + 1
  if (tag[j] !== '{') return null
  let depth = 0
  const start = j
  while (j < tag.length) {
    const c = tag[j]
    if (c === '{') depth++
    else if (c === '}') {
      depth--
      if (depth === 0) return tag.slice(start + 1, j)
    }
    j++
  }
  return null
}

/** dataSource 是不是**运行时数据**(不是字面量数组)。 */
function isRuntimeDataSource(tag: string): boolean {
  const expr = propExpression(tag, 'dataSource')
  if (expr === null) return false
  const trimmed = expr.trim()
  if (!trimmed) return false
  // 字面量数组 ⇒ 静态表 (数据是写死的, 不会因取不到而变空)
  return !trimmed.startsWith('[')
}

/** 表格有没有显式接管空态。 */
function declaresEmptyText(tag: string): boolean {
  return /\blocale\s*=\s*\{\{/.test(tag) && /emptyText/.test(tag)
}

/**
 * ⭐ 找出"渲染运行时数据、却没显式接管空态"的表。
 * 返回 [文件, 表的开标签摘要]。
 */
export function tablesWithoutEmptyText(files: Map<string, string>): { file: string; tag: string }[] {
  const bad: { file: string; tag: string }[] = []
  for (const [file, text] of files) {
    for (const tag of tableOpenTags(text)) {
      if (isRuntimeDataSource(tag) && !declaresEmptyText(tag)) {
        bad.push({ file, tag: tag.slice(0, 120) })
      }
    }
  }
  return bad
}

/**
 * ⭐ 找出"用了空态声明、却没登记"的文件 (清单 ≠ 覆盖)。
 *
 * 判定: 源码里出现 `<Empty` 或 `emptyText` ⇒ 这处**在向用户断言一份数据的状态**。
 */
export function unregisteredEmptyFiles(files: Map<string, string>): string[] {
  const registered = new Set(FETCH_STATE_CONSUMERS.map((c) => c.file))
  const exempt = new Set(FETCH_STATE_EXEMPT_EMPTY_FILES.map((e) => e.file))
  const out: string[] = []
  for (const [file, text] of files) {
    if (registered.has(file) || exempt.has(file)) continue
    if (/<Empty\b/.test(text) || /emptyText/.test(text)) out.push(file)
  }
  return out
}

/**
 * ⭐ 找出"登记为消费点、却没真的调用共享判定"的文件。
 *
 * ⚠️ 判据要求的是**调用表达式** `fetchPhase(`, 不是 import ——
 *   import 行不含 `fetchPhase(`, 所以"只 import 不用"过不了这一关。
 *   (8-Q 的教训: 提到过 ≠ 真的用了。)
 */
export function consumersWithoutSharedDecision(files: Map<string, string>): string[] {
  const out: string[] = []
  for (const c of FETCH_STATE_CONSUMERS) {
    const text = files.get(c.file)
    if (text === undefined) continue
    if (!/fetchPhase\s*\(/.test(text)) out.push(c.file)
  }
  return out
}

/**
 * ⭐ 抽出 `fetchPhase(...)` 的**实参文本** (每个调用一段)。
 *
 * ⚠️ 用括号配对扫, 不用正则: 实参是一个跨行的对象字面量,
 *   正则切不出来 (8-T 实测踩过同款坑: 单花括号匹配不到)。
 */
export function fetchPhaseArgs(text: string): string[] {
  const out: string[] = []
  const re = /fetchPhase\s*\(/g
  let m: RegExpExecArray | null
  while ((m = re.exec(text)) !== null) {
    let j = m.index + m[0].length
    let depth = 1
    const start = j
    while (j < text.length && depth > 0) {
      const c = text[j]
      if (c === '(') depth++
      else if (c === ')') depth--
      j++
    }
    out.push(text.slice(start, j - 1))
    re.lastIndex = j
  }
  return out
}

/**
 * ⭐⭐⭐ 「用数据长度做渲染门控」的**提取器** (批次 8-Y)。
 *
 * 判据: `{X.length > 0 && (` —— 条件渲染的门控里直接用了数据长度。
 *
 * ⭐⭐⭐ 为什么它是**空态声明**的一种 (而反向守卫却看不见):
 *   请求挂了 ⇒ 整块**消失** ⇒ 页面上既没有「取不到」也没有「没有」
 *   ⇒ 那不是假话, 是**沉默**: 用户连"有这一节"都不知道。
 *   而 `unregisteredEmptyFiles` 只扫 `<Empty`/`emptyText` ⇒ 只认**显式**空态。
 *
 * ⚠️ 提取器自己**必须剥注释** (而不是依赖调用方传进来的文本已经剥过):
 *   否则"喂一份带注释的坏数据"就能证明判据失明。
 */
export const LENGTH_GATE_PATTERN = /\{\s*[A-Za-z_][\w.]*\.length\s*>\s*0\s*&&/g

/** 每个文件用长度做门控的处数 (只算**剥掉注释后**的代码)。 */
export function lengthGatedCounts(files: Map<string, string>): Map<string, number> {
  const out = new Map<string, number>()
  for (const [file, text] of files) {
    const n = (stripComments(text).match(LENGTH_GATE_PATTERN) ?? []).length
    if (n > 0) out.set(file, n)
  }
  return out
}

/** 用了长度门控、却没登记的文件 (清单 ≠ 覆盖)。 */
export function unregisteredLengthGatedFiles(files: Map<string, string>): string[] {
  const registered = new Set(FETCH_STATE_LENGTH_GATED_FILES.map((g) => g.file))
  return [...lengthGatedCounts(files).keys()].filter((f) => !registered.has(f)).sort()
}

/** 登记了、但处数对不上的 (同一个文件里又长出了一处, 或旧的被改掉了)。 */
export function lengthGateCountMismatches(
  files: Map<string, string>,
): { file: string; expected: number; actual: number }[] {
  const counts = lengthGatedCounts(files)
  const out: { file: string; expected: number; actual: number }[] = []
  for (const g of FETCH_STATE_LENGTH_GATED_FILES) {
    const actual = counts.get(g.file) ?? 0
    if (actual !== g.occurrences) out.push({ file: g.file, expected: g.occurrences, actual })
  }
  return out
}

/**
 * ⭐ 找出"接了共享判定、却没把**失败信号**接进去"的消费点。
 *
 * ⭐⭐ 为什么这条独立存在 (8-T 实测补记):
 *   `fetchPhase({ loading, count: n })` —— 调用了共享判定, 但**没把 error 接进去**。
 *   ⇒ 判定永远返回 empty/ready ⇒ 请求挂了照样显示"没有"。
 *   ⇒ 这是**接对了函数、没接对信号** —— 只查"调用了 fetchPhase("完全看不见它。
 *   ⇒ 而它恰恰就是 8-T 修掉的那些缺陷的原形 (只判 `length === 0`)。
 */
export function consumersWithoutFailureSignal(files: Map<string, string>): string[] {
  const out: string[] = []
  for (const c of FETCH_STATE_CONSUMERS) {
    const text = files.get(c.file)
    if (text === undefined) continue
    const args = fetchPhaseArgs(text)
    // 一个调用都没有 ⇒ 归另一条判据 (consumersWithoutSharedDecision) 管
    if (args.length === 0) continue
    // ⚠️ 必须同时认得**简写**形式: `fetchPhase({ loading, error, count: n })`
    //   (DocumentManager 就是这么写的) —— 只认 `error:` 会把它误判成漏接。
    const wired = args.some((a) => /\berror\b/.test(a) || /\bdegraded\b/.test(a))
    if (!wired) out.push(c.file)
  }
  return out
}

/**
 * ⭐ 切出某个**顶层函数**的函数体 (从它的 def 行到下一个顶层 def 行)。
 *
 * ⭐⭐ 为什么必须按函数切段 (2026-10-31 批次 8-T 实测踩到):
 *   `"degraded": True` 在 tracer.py 里出现**两次** ——
 *   aggregate_traces 的降级分支与 aggregate_llm_cost 的降级分支。
 *   ⇒ 只对**整个文件**断言"True 出现过"的话, 改坏其中一个,
 *     另一个仍然能满足它 ⇒ 那条断言成了**弱代理**
 *     (消息写着"aggregate_traces 的降级路径", 判的却是"文件里某处有 True")。
 *   ⇒ 8-T 的第一版守卫就是这么写的, 被随后的变异自证当场咬出。
 */
export function functionBody(text: string, name: string): string {
  const start = text.indexOf(`def ${name}(`)
  if (start < 0) return ''
  const next = text.indexOf('\ndef ', start + 1)
  return next < 0 ? text.slice(start) : text.slice(start, next)
}

/** ⭐ 数一个模式在文本里出现几次 (countOf 的语义: 出现**次数**, 不是 findall 的组内容)。 */
export function countMatches(text: string, pattern: RegExp): number {
  return (text.match(pattern) ?? []).length
}

// ============================================================
// 用例
// ============================================================

describe('共享判定 (fetchPhase) —— 规则只有一处', () => {
  it('⭐⭐ 五个相位各自可判', () => {
    expect(fetchPhase({})).toBe('ready')
    expect(fetchPhase({ count: 3 })).toBe('ready')
    expect(fetchPhase({ count: 0 })).toBe('empty')
    expect(fetchPhase({ loading: true })).toBe('loading')
    expect(fetchPhase({ error: 'boom' })).toBe('error')
    expect(fetchPhase({ degraded: true })).toBe('degraded')
  })

  it('⭐⭐ 优先级: error > loading > degraded > empty > ready', () => {
    // 失败时显示「正在取…」是撒谎 ⇒ error 必须压过 loading
    expect(fetchPhase({ error: 'x', loading: true, degraded: true, count: 0 })).toBe('error')
    // 请求在飞时不该说"没有"
    expect(fetchPhase({ loading: true, degraded: true, count: 0 })).toBe('loading')
    // 降级时那个空是"算不出来" ⇒ degraded 必须压过 empty
    expect(fetchPhase({ degraded: true, count: 0 })).toBe('degraded')
  })

  it('⭐⭐ 文案真相源: 失败与降级都必须**明确否定「没有」这个读法**', () => {
    for (const key of ['error', 'degraded'] as const) {
      const n = FETCH_NOTICE[key]
      expect(n.title.length, `${key} 的标题是空的`).toBeGreaterThan(0)
      expect(n.hint.length, `${key} 的说明是空的`).toBeGreaterThan(0)
      // 光说「取不到」不够 —— 用户可能仍读成"那就是没有"。
      expect(n.hint, `${key} 的说明没有否定「没有」`).toMatch(/没(取到|算出来)/)
    }
  })
})

describe('消费点登记 —— 清单 ≠ 覆盖', () => {
  const files = sourceMap()

  it('⭐ 登记的每个消费点, 文件都要真实存在', () => {
    const missing = FETCH_STATE_CONSUMERS.filter((c) => !files.has(c.file)).map((c) => c.file)
    expect(missing, '登记表里指向了不存在的文件').toEqual([])
  })

  it('⭐⭐ 登记的每个消费点, 都**真的调用**共享判定 (不是只 import)', () => {
    const bad = consumersWithoutSharedDecision(files)
    expect(
      bad,
      '这些消费点登记了却没用共享判定 ⇒ 规则又散出去了。\n'
        + '  ⇒ 改成 fetchPhase({...}) 判定, 别自己写 length === 0。',
    ).toEqual([])
  })

  it('⭐⭐⭐ 源码里新长出来的空态声明, 必须登记 (否则守卫失明)', () => {
    const bad = unregisteredEmptyFiles(files)
    expect(
      bad,
      '这些文件在向用户断言数据状态, 但既不在消费点登记表、也不在豁免表里。\n'
        + '  ⇒ 要么按「取不到 ≠ 没有」修, 要么在 FETCH_STATE_EXEMPT_EMPTY_FILES 里写清豁免理由。',
    ).toEqual([])
  })

  it('⭐⭐⭐ 每个消费点都必须把**失败信号**接进判定 (不是只判 count)', () => {
    const bad = consumersWithoutFailureSignal(files)
    expect(
      bad,
      '这些消费点接了共享判定, 却没把 error/degraded 接进去 ⇒ 请求挂了照样显示"没有"\n'
        + '  ⇒ fetchPhase({ loading, error: xxx, count: n }) —— 失败信号不能少。',
    ).toEqual([])
  })

  it('⭐ 豁免必须写理由 (空理由等于没登记)', () => {
    for (const e of FETCH_STATE_EXEMPT_EMPTY_FILES) {
      expect(e.reason.trim().length, `${e.file} 的豁免理由是空的`).toBeGreaterThan(0)
      expect(files.has(e.file), `豁免表指向了不存在的文件: ${e.file}`).toBe(true)
    }
  })

  it('⭐⭐⭐ 用长度做渲染门控的地方, 必须登记 (隐式空态**也是**空态声明)', () => {
    const bad = unregisteredLengthGatedFiles(files)
    expect(
      bad,
      '这些文件用 `{X.length > 0 && …}` 把整块藏起来 ⇒ 接口一挂就是**沉默的失败**\n'
        + '  (页面上既没有「取不到」也没有「没有」, 用户连"有这一节"都不知道)。\n'
        + '  ⇒ 要么改走 fetchPhase 明说「取不到」, 要么在 FETCH_STATE_LENGTH_GATED_FILES 里登记并写清理由。',
    ).toEqual([])
  })

  it('⭐⭐⭐ 登记的处数必须对得上 (同一个文件里又长出一处隐式空态)', () => {
    const bad = lengthGateCountMismatches(files)
    expect(
      bad.map((b) => `${b.file}: 登记 ${b.expected} 处, 实际 ${b.actual} 处`),
      '长度门控的处数变了 ⇒ 又长出了一处隐式空态, 或者旧的被改掉了 ⇒ 两边都要重新确认。',
    ).toEqual([])
  })

  it('⭐ 长度门控登记表必须写理由 (空理由等于没登记)', () => {
    for (const g of FETCH_STATE_LENGTH_GATED_FILES) {
      expect(g.reason.trim().length, `${g.file} 的登记理由是空的`).toBeGreaterThan(0)
      expect(files.has(g.file), `登记表指向了不存在的文件: ${g.file}`).toBe(true)
    }
  })

  it('⭐⭐⭐ 渲染运行时数据的表, 必须显式接管它的空态', () => {
    const bad = tablesWithoutEmptyText(files)
    expect(
      bad.map((b) => `${b.file}: ${b.tag.replace(/\s+/g, ' ')}`),
      '这些表渲染的是运行时数据, 却不声明 emptyText ⇒ 请求挂了会落回 antd 默认的\n'
        + '「暂无数据」—— 那是一句关于现实的断言。\n'
        + '  ⇒ 加上 locale={{ emptyText: <FetchNotice .../> }}。',
    ).toEqual([])
  })
})

describe('错误状态分域 (8-T 的根因之一)', () => {
  const store = readFileSync(join(SRC, 'stores', 'workforce.ts'), 'utf-8')

  it('⭐⭐ 名册 / 任务 / 动作各有各的错误字段', () => {
    expect(store).toMatch(/rosterError:\s*string\s*\|\s*null/)
    expect(store).toMatch(/tasksError:\s*string\s*\|\s*null/)
    expect(store).toMatch(/actionError:\s*string\s*\|\s*null/)
  })

  it('⭐⭐⭐ 不许再有那个"谁都在写、没人读"的共用 error 字段', () => {
    // 以前: 6 个操作都往 `error` 里写, 而**没有任何组件读它**
    // ⇒ 请求挂了没人知道 ⇒ 界面把它渲染成「没有」。
    const declared = store.match(/^\s{2}error:\s*string\s*\|\s*null\s*$/gm)
    expect(declared, '共用 error 字段又回来了 —— 错误会串台, 且没人读它').toBeNull()
  })
})

describe('后端降级信号 (不改表, 只在响应体加字段)', () => {
  it('⭐⭐ trace 账本: 降级路径必须带 degraded=True, 成功路径带 degraded=False', () => {
    const tracer = readFileSync(join(BACKEND, 'app', 'observability', 'tracer.py'), 'utf-8')
    // ⭐⭐ 按**函数**切段判 —— 见 functionBody 的说明:
    //   整个文件里 `"degraded": True` 有两处, 不切段的话
    //   "aggregate_traces 的降级路径没有 degraded=True" 这条断言会被
    //   aggregate_llm_cost 的那一处满足 ⇒ 改坏聚合函数也不红(实测踩到)。
    const tracesBody = functionBody(tracer, 'aggregate_traces')
    expect(tracesBody, '没找到 aggregate_traces 的函数体 ⇒ 判据锚点漂移了').not.toBe('')
    expect(
      countMatches(tracesBody, /"degraded":\s*True/g),
      'aggregate_traces 的降级路径没有 degraded=True ⇒ 账本读不出来时界面会显示"运行数 0"',
    ).toBe(1)
    expect(
      countMatches(tracesBody, /"degraded":\s*False/g),
      'aggregate_traces 的成功路径没有 degraded=False ⇒ 前端无法区分"真的 0"与"读不出来"',
    ).toBe(1)

    const costBody = functionBody(tracer, 'aggregate_llm_cost')
    expect(costBody, '没找到 aggregate_llm_cost 的函数体 ⇒ 判据锚点漂移了').not.toBe('')
    expect(
      costBody,
      'aggregate_llm_cost 的降级路径没有 degraded=True ⇒ 成本面板会显示"¥0.00"',
    ).toMatch(/\{\*\*empty,\s*"degraded":\s*True\}/)
    expect(
      countMatches(costBody, /"degraded":\s*False/g),
      'aggregate_llm_cost 的成功路径没有 degraded=False',
    ).toBe(1)
  })

  it('⭐⭐ 大盘: 图谱/FAQ 降级必须能被前端看见', () => {
    const dash = readFileSync(join(BACKEND, 'app', 'modules', 'dashboard', 'router.py'), 'utf-8')
    expect(dash, 'dashboard 响应没有 graph_degraded').toMatch(/"graph_degraded":\s*bool\(/)
    expect(dash, 'dashboard 响应没有 faq_degraded').toMatch(/"faq_degraded":\s*not faq_ok/)
  })
})

describe('⭐ 反向自检 —— 判据必须能红', () => {
  it('⭐⭐ 把某个消费点的 fetchPhase 调用删掉 ⇒ T4 立刻报出来', () => {
    const files = sourceMap()
    // ⭐ 2026-12-16 S5: 靶子换成新页面 (旧 EmployeesRoster 已删) —— 仍是登记在册的消费点。
    const target = 'components/pages/DevicesPage.tsx'
    const before = consumersWithoutSharedDecision(files)
    expect(before, '基线就不干净 —— 反向自检没法证明判据有牙齿').toEqual([])

    // 把 fetchPhase( 改成别的调用 (模拟"把用法整个删掉")
    const mutated = new Map(files)
    mutated.set(target, files.get(target)!.replace(/fetchPhase\s*\(/g, 'legacyJudge('))
    const after = consumersWithoutSharedDecision(mutated)
    expect(after, '判据没咬住 —— 只 import 不调用也算过').toContain(target)
  })

  it('⭐⭐ 把失败信号摘掉 ⇒ "失败信号接进判定"那条立刻报出来', () => {
    // ⭐ 这一条对应 8-T 修掉的缺陷**原形**:
    //   `fetchPhase({ loading, count: n })` —— 接对了函数, 没接对信号。
    const files = sourceMap()
    // ⭐ 2026-12-16 S5: 靶子换成新页面 (旧 EmployeesRoster 已删)。
    const target = 'components/pages/DevicesPage.tsx'
    const before = consumersWithoutFailureSignal(files)
    expect(before, '基线就不干净 —— 反向自检没法证明判据有牙齿').toEqual([])

    const mutated = new Map(files)
    mutated.set(
      target,
      files
        .get(target)!
        .replace(
          'fetchPhase({ loading, error, count: rows.length })',
          'fetchPhase({ loading, count: rows.length })',
        ),
    )
    expect(
      consumersWithoutFailureSignal(mutated),
      '判据没咬住 —— 失败信号掉了它也不报',
    ).toContain(target)
  })

  it('⭐⭐ 把判定里的 degraded 分支去掉 ⇒ T1 立刻报出来', () => {
    // 直接验证"降级优先于空"这条性质不是恒真的
    const hacked = (i: { error?: string | null; loading?: boolean; degraded?: boolean; count?: number }) => {
      if (i.error) return 'error'
      if (i.loading) return 'loading'
      if (i.count === 0) return 'empty'
      return 'ready'
    }
    expect(hacked({ degraded: true, count: 0 }), '去掉 degraded 分支后判据没变 —— 它本来就没在守').toBe('empty')
    expect(fetchPhase({ degraded: true, count: 0 }), '真判据必须把降级判成 degraded').toBe('degraded')
  })

  it('⭐⭐ 拿一张"偷懒的表"喂判据 ⇒ 必须被抓出来', () => {
    const mutated = new Map<string, string>([
      [
        'components/Fake.tsx',
        'const x = <Table dataSource={rows} columns={cols} size="small" />',
      ],
    ])
    const bad = tablesWithoutEmptyText(mutated)
    expect(bad.length, '判据没抓到没声明 emptyText 的表').toBe(1)
    expect(bad[0].file).toBe('components/Fake.tsx')
  })

  it('⭐⭐⭐ 拿一份"带隐式空态的文件"喂判据 ⇒ 必须被抓出来', () => {
    const mutated = new Map<string, string>([
      ['components/Fake.tsx', 'const x = {rows.length > 0 && <div>rows</div>}'],
    ])
    expect(
      unregisteredLengthGatedFiles(mutated),
      '判据没抓到用长度做门控的隐式空态 ⇒ 它对这一整类失明',
    ).toContain('components/Fake.tsx')
  })

  it('⭐⭐⭐ 同一个文件里多一处隐式空态 ⇒ 处数对不上, 必须报出来', () => {
    const files = sourceMap()
    const target = 'components/ChatWindow.tsx'
    expect(
      lengthGateCountMismatches(files),
      '基线就不干净 —— 反向自检没法证明判据有牙齿',
    ).toEqual([])

    const mutated = new Map(files)
    mutated.set(target, `${files.get(target)!}\nconst extra = {rows.length > 0 && <div/>}\n`)
    expect(
      lengthGateCountMismatches(mutated).map((b) => b.file),
      '判据没咬住 —— 同一个文件里又长出一处隐式空态它也不报',
    ).toContain(target)
  })

  it('⭐⭐⭐ 注释里的代码样例**不算** (剥注释必须真的剥掉)', () => {
    // ⚠️ 这条防的是"判据把注释当代码" ⇒ 假红 (8-Y 实测踩到:
    //   我在 ChiefHome 的注释里贴了旧写法 `{employees.length > 0 && …}`,
    //   判据当场把它数成一处 ⇒ 逼我改注释, 而不是判据该改的地方)。
    const mutated = new Map<string, string>([
      ['components/Fake.tsx', '// 以前是 {rows.length > 0 && <div/>}\nconst y = 1\n'],
    ])
    expect(
      unregisteredLengthGatedFiles(mutated),
      '判据把注释里的代码样例当成了真代码 ⇒ 假红',
    ).toEqual([])
  })
})

// ============================================================
// 计数的三态写法 (批次 8-AB)
// ============================================================

/**
 * ⭐⭐⭐ 计数在页签/徽标里的三态 (批次 8-AB) —— 共享判定的**唯一**出处。
 *
 * ⭐⭐⭐ 为什么要有这一层 (实测缺陷, 不是推演):
 *   两处页签标签各自写了一份判断, 两份都写错了:
 *     · 员工工作台「任务 (0)」: store 失败时把 total **清零**却仍记着 scope
 *       ⇒ 标签写「任务 (0)」, 而**同一块面板**的正文正在说「取不到这份数据」
 *       ⇒ 同一屏两句话互相打架 ⇒ 用户读成"这个员工没有任务" ⇒ 于是**再派一单**。
 *     · 任务台「任务台 (0)」: 标签只判 `phase === 'error'`
 *       ⇒ **加载中**显示 store 的初始值 0 ⇒ "还没取过"被渲染成"真的是 0"。
 *
 * ⭐⭐⭐ 三态必须**互不相同** (AGENTS.md §172):
 *   · '?' = **取过了, 但取挂了** ⇒ 有话可说, 用户该知道并能重试
 *   · '—' = **还没取到 / 还在取 / 算不出来** ⇒ 没有数可显示
 *   · N   = **真的是这个数** (0 也是真话)
 *   ⇒ 把 '?' 与 '—' 合成一个 ⇒ 用户读不出"没取过"与"取不到"的区别。
 */
describe('计数的三态写法 (countLabel) —— 取不到 / 还没取过 / 真值必须可区分', () => {
  it('⭐⭐⭐ 取不到 ⇒ 显示「?」(取过了但取挂了, 必须有话可说)', () => {
    expect(countLabel({ count: 0, phase: 'error' })).toBe(UNKNOWN_COUNT_LABEL)
    // ⭐ 关键格: 不许落回 '0' —— 那正是"算出来是 0"的读法
    expect(countLabel({ count: 0, phase: 'error' })).not.toBe('0')
  })

  it('⭐⭐ 还在取 ⇒ 显示「—」(还没有数, 不是 0)', () => {
    expect(countLabel({ count: 0, phase: 'loading' })).toBe(NOT_FETCHED_COUNT_LABEL)
  })

  it('⭐⭐ 算不出来(degraded) ⇒ 显示「—」(不是 0, 也不是问号)', () => {
    // ⚠️ degraded ≠ error: 后端**主动说**算不出来(它还在跑)
    //   ⇒ 用 '—'(没有数)而不是 '?'(取挂了) —— 两者不是一回事。
    expect(countLabel({ count: 0, phase: 'degraded' })).toBe(NOT_FETCHED_COUNT_LABEL)
  })

  it('⭐⭐ 还没取过(count=null) ⇒ 显示「—」(口径不匹配 / 还没加载)', () => {
    expect(countLabel({ count: null, phase: 'empty' })).toBe(NOT_FETCHED_COUNT_LABEL)
  })

  it('⭐⭐⭐ 真的有 0 ⇒ 显示「0」(正对照: 真话不许被降级成问号)', () => {
    expect(countLabel({ count: 0, phase: 'empty' })).toBe('0')
    expect(countLabel({ count: 0, phase: 'empty' })).not.toBe(UNKNOWN_COUNT_LABEL)
  })

  it('⭐⭐ 真的有 5 ⇒ 显示「5」(真值不被改写)', () => {
    expect(countLabel({ count: 5, phase: 'ready' })).toBe('5')
  })
})

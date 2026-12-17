/**
 * ============================================================
 * e2eRaceHygiene.test.ts — e2e 里不许"读一次就判" (2026-10-31 批次 8-W)
 * ============================================================
 *
 * ⭐⭐ 这条纪律的来历 (8-U 实测踩到, 8-W 清干净):
 *   "断言异步到位的值必须用**会重试**的断言"。
 *   浏览器级用例里最常见的写法是:
 *       const text = (await loc.innerText()) || ''
 *       expect(text).toContain('…')
 *   —— 它**读一次**就判。而那个值常常是**异步**才到位的
 *   (KPI 数字、分组计数、页签计数、面板正文、详情面板的文件名…)。
 *   ⇒ 负载一重, 它读到的是**中间态** ⇒ 用例假红。
 *   ⭐ 症状极具欺骗性: 它看起来像"界面显示了错的数", 而真因是"断言早了一拍"。
 *
 * ⭐⭐ 判据 (为什么不是"禁掉 innerText"):
 *   · 有些读**必须**存在: 从文本里**提取**一个 token(密码、run_id),
 *     或者取**基线快照**再跟改动后比 —— 那些是提取, 不是"判在不在"。
 *   ⇒ 所以规则是: **每一次读一次, 都必须落在下面两处之一**:
 *       ① `expect.poll(...)` 的回调里 —— 它天然会重试;
 *       ② 显式标注 `// e2e-allow: <理由>` 的行 —— 提取/基线, 人工认账。
 *     两处都不是 ⇒ 红。
 *
 * ⭐⭐⭐ 必须**同时**守肯定式:
 *   只守否定式的话, 有人把整个 `expect.poll` 块删掉也能全绿
 *   (⇒ "判据所在的文件自己不算覆盖" / "只守否定式会被整段删掉骗过")。
 *   ⇒ 另加一条**数量闸门**: e2e 里 `expect.poll(` 的调用数不得少于 N。
 *   N 取当前实测值(2026-10-31: 30) —— 少了就是在**倒退**, 多了没关系。
 *
 * ⚠️ 扫的是 `frontend/e2e/**` 下**全部** .ts (含 roles.ts / api.ts 等 helper),
 *   因为"读一次"最容易出现在 helper 里, 而 helper 的返回值照样被拿去断言。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const E2E = join(__dirname, '..', 'e2e')

function allFiles(dir: string, exts: string[]): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...allFiles(full, exts))
    else if (exts.some((e) => entry.endsWith(e))) out.push(full)
  }
  return out
}

const FILES = allFiles(E2E, ['.ts'])

/** 读一次的形状: `await <表达式>.innerText() / .textContent() / .innerHTML()`。 */
const READ_ONCE = /await[\s\S]{0,80}?\.(innerText|textContent|innerHTML)\(\)/

/** 显式放行的标记。 */
const ALLOW_MARK = 'e2e-allow:'

/** `expect.poll(` 的调用次数下限 (当前实测值; 少了 = 倒退)。
 *  ⚠️ S5 前端全量重构: 旧 44 份 spec 已删、新 8 份 spec / 16 条用例;
 *    下限按新套件实测值 6 重设（防继续被删）。 */
const MIN_POLL_CALLS = 6

interface Hit {
  file: string
  line: number
  text: string
  why: string
}

function countChar(s: string, ch: string): number {
  let n = 0
  for (const c of s) if (c === ch) n++
  return n
}

/**
 * 找出所有"读一次"的行, 并判断它是否落在 `expect.poll(` 的回调里。
 *
 * ⭐ 怎么判断"在 poll 里面":
 *   用**花括号深度**而不是缩进 —— 缩进会被 prettier 重排, 深度不会。
 *   看到 `.poll(` 时记下当时的深度; 之后深度大于它 ⇒ 在回调体内;
 *   深度回落到它 ⇒ 回调结束。
 */
function scanFile(rel: string, abs: string): { hits: Hit[]; pollCalls: number } {
  const lines = readFileSync(abs, 'utf-8').split(/\r?\n/)
  const hits: Hit[] = []
  let pollCalls = 0
  let brace = 0
  let pollBrace = -1
  let paren = 0
  let pollParen = -1

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    // ⭐ 两种"在 poll 里"的形态都要认:
    //   ① 带花括号的回调体 (多行写) ⇒ 花括号深度比 poll 深;
    //   ② 一行式回调 (`async () => (await x.innerText()) || ''`) ⇒ 圆括号深度比 poll 深。
    const inPoll =
      (pollBrace >= 0 && brace > pollBrace) || (pollParen >= 0 && paren > pollParen)

    if (READ_ONCE.test(line)) {
      const hasAllow = line.includes(ALLOW_MARK)
      if (!inPoll && !hasAllow) {
        hits.push({
          file: rel,
          line: i + 1,
          text: line.trim(),
          why: inPoll
            ? '（判定器失灵：这一行看起来在 poll 里）'
            : '既不在 expect.poll 回调里, 也没有 // e2e-allow: 标注',
        })
      }
    }

    const opensPoll = line.includes('.poll(')
    if (opensPoll) {
      pollCalls++
      pollBrace = brace
      pollParen = paren
    }

    brace += countChar(line, '{') - countChar(line, '}')
    paren += countChar(line, '(') - countChar(line, ')')
    // ⚠️ 只在**不是**本行开启的 poll 上做收尾 ——
    //   否则刚设的 pollBrace/pollParen 会在同一行被自己的"深度回落"判定清掉。
    if (!opensPoll) {
      if (pollBrace >= 0 && brace <= pollBrace) pollBrace = -1
      if (pollParen >= 0 && paren <= pollParen) pollParen = -1
    }
  }
  return { hits, pollCalls }
}

const SCANNED = FILES.map((f) => ({ rel: relative(E2E, f).replace(/\\/g, '/'), abs: f })).map((f) => ({
  ...f,
  ...scanFile(f.rel, f.abs),
}))

const ALL_HITS = SCANNED.flatMap((s) => s.hits)
const TOTAL_POLL_CALLS = SCANNED.reduce((n, s) => n + s.pollCalls, 0)

describe('e2e 竞态卫生 (8-W)', () => {
  it('⭐⭐⭐ 扫描器本身有效: 它**看得见**已知的读一次点 (自证)', () => {
    expect(FILES.length, '没扫到任何 e2e 文件 —— 扫描路径失效了(守卫会假绿)').toBeGreaterThan(10)
    // 扫描器必须能看见**标记过的**那一处(否则它可能整体失明)
    const marked = SCANNED.some((s) =>
      readFileSync(s.abs, 'utf-8').includes(ALLOW_MARK),
    )
    expect(marked, '扫描器没看见任何 e2e-allow 标记 ⇒ 它可能整体失明了').toBe(true)
  })

  it('⭐⭐⭐ 每一处"读一次"都必须落在 poll 回调里, 或显式标注 e2e-allow', () => {
    expect(
      ALL_HITS.map((h) => `${h.file}:${h.line}  ${h.text}\n    ⇒ ${h.why}`),
      `\n有 ${ALL_HITS.length} 处"读一次就判"的写法:\n`
        + `  · 它读到的是**中间态** ⇒ 负载一重就假红(症状像"界面显示错了")。\n`
        + `  · 修法: 改成会重试的断言 (toContainText / toHaveText / expect.poll);\n`
        + `    确实是"提取/基线"的, 就加一行 // e2e-allow: <理由> 认账。\n`
        + ALL_HITS.map((h) => `${h.file}:${h.line}`).join('\n'),
    ).toEqual([])
  })

  it('⭐⭐ 会重试的断言不许被删光 (数量闸门 · 防"整段删掉"骗过否定式判据)', () => {
    expect(
      TOTAL_POLL_CALLS,
      `e2e 里 expect.poll( 的调用只剩 ${TOTAL_POLL_CALLS} 个 (下限 ${MIN_POLL_CALLS}) `
        + `⇒ 会重试的断言被删掉了 —— 那是本批清扫的成果在倒退。`,
    ).toBeGreaterThanOrEqual(MIN_POLL_CALLS)
  })
})

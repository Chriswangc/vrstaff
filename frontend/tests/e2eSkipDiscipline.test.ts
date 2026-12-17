/**
 * ============================================================
 * e2eSkipDiscipline.test.ts — 浏览器级用例的**停用纪律**守卫
 * ============================================================
 *
 * 事故（2026-12-08 切片 4 · 4-15 转正时清点出来的）:
 *   浏览器级 e2e 里有 **4 条**用例挂着 `test.skip(true, '…本机未跑完整栈 ⇒ 仍未验证')`
 *   —— 跳过理由在写下时**为真**，但环境修好之后它**悄悄变成假**：
 *     · 「夹具造不出来」 ⇒ 切片 3 给了包自带写工具（IT 工单, EXTERNAL 档）⇒ 已不成立
 *     · 「本机未跑完整栈」 ⇒ 切片 4 · 4-11 把完整栈跑通了 ⇒ 已不成立
 *   ⇒ 这 4 条用例**一直零覆盖**，而 CI/本地都只报「skip」，
 *      看上去像"环境不支持"，实际上**环境早就能跑了**。
 *   ⇒ 这就是本项目最忌讳的那句「**skip ≠ 通过**」被自己违反了。
 *
 * ⭐⭐ 这条守卫守的是**性质**，不是「某几个文件长这样」:
 *   R1 浏览器级 e2e 里**不许**出现「恒真停用」的 skip：
 *      · `test.skip(true, …)` —— 条件恒真 ⇒ 等于「把这条用例永久停用」
 *      · `describe.skip(…)` / `test.describe.skip(…)` —— 整组停用
 *      ⇒ 停用必须**由运行期事实驱动**（条件式 skip），
 *        否则它就成了「绕过覆盖」的合法后门。
 *   R2 ⭐⭐ 每条 skip 都必须**写清它为什么现在不适用**：
 *      理由为空 ⇒ 读者无法判断它是「环境事实」还是「懒得跑」。
 *   R3 ⭐⭐⭐ **反向自检**：判据本体必须还认得出一份**坏样本**
 *      （否则 R1/R2 可能因为判据没生效而**恒绿** = 守卫成了装饰）。
 *
 * ⭐⭐⭐ 为什么判据落在**源码结构**上，而不是「某个文件里有没有那句话」:
 *   「按事实 skip」与「永久停用」在**理由文本**上长得几乎一样
 *   （都会写"因为…所以跳过"）⇒ 文本扫描分不开。
 *   ⇒ 唯一能区分它们的是**条件是不是运行期事实**：
 *     · 恒真 (`true`) ⇒ 永久停用
 *     · 变量/调用/比较表达式 ⇒ 事实驱动
 *   ⇒ 判据必须读**调用形态**（`test.skip(<参数>)` 的第一个实参）。
 *
 * ⚠️ 只扫 `frontend/e2e/**` 下的 `.spec.ts`:
 *   helper（roles.ts / api.ts / approvalFixtures.ts）里**不该**有 skip
 *   —— 真有的话也是同一个病；但扫描面先收在用例文件上，
 *   避免把"helper 里的一行注释"误判成停用。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const E2E = join(__dirname, '..', 'e2e')

function allSpecFiles(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) out.push(...allSpecFiles(full))
    else if (entry.endsWith('.spec.ts')) out.push(full)
  }
  return out
}

const FILES = allSpecFiles(E2E)

/**
 * 判据本体（可独立喂合成文本 ⇒ 才有反向自检）。
 *
 * @param src   一份 e2e 用例文件的源码
 * @returns 违规项列表（空 = 合规）
 */
export function skipDisciplineViolations(src: string): string[] {
  const out: string[] = []

  // ── R1a: 整组停用 ───────────────────────────────────────────
  //   `describe.skip(` / `test.describe.skip(` ⇒ 这一整组用例都不跑。
  //   ⚠️ 历史上 approvals.spec.ts 整份 describe.skip ⇒ 5 条用例零覆盖,
  //   而报告里只显示"5 skipped"（看着像"环境不支持"）。
  if (/\b(?:test\.)?describe\.skip\s*\(/.test(src)) {
    out.push(
      '出现 describe.skip / test.describe.skip ⇒ 整组用例都不跑 ⇒ ' +
        '零覆盖却只报成"skipped"。要停用请改成**用例体内**的条件式 skip。',
    )
  }

  // ── R1b: 恒真停用 ───────────────────────────────────────────
  //   `test.skip(true, …)` ⇒ 条件恒真 ⇒ 这条用例被**永久**停用。
  //   ⚠️ 判据落在**实参形态**上：只有**恒真**才算永久停用；
  //   变量 / 比较表达式 / 函数调用都是"事实驱动"，那是允许的。
  //   （扫描要避开注释里的 `test.skip(true,` —— 注释是给人看的说明。）
  const stripped = stripComments(src)
  // ⭐⭐ 恒真的**三种写法**都要挡住（否则绕过太容易）：
  //   ① `true` —— 字面量；
  //   ② `!!x`  —— 双重否定恒为真；
  //   ③ `ALWAYS` —— 本文件里**被赋值为 true 的常量**（`const ALWAYS = true`）。
  const trueConsts = new Set<string>()
  for (const cm of stripped.matchAll(/\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*true\b/g)) {
    trueConsts.add(cm[1])
  }
  const callRe = /\btest\.skip\s*\(\s*([^,)]+)/g
  let m: RegExpExecArray | null
  while ((m = callRe.exec(stripped)) !== null) {
    const arg = m[1].trim()
    const isAlways =
      arg === 'true' ||
      /^!\s*!\s*[\w.()[\]$]+$/.test(arg) ||
      (trueConsts.has(arg) && !/[=!<>]/.test(arg))
    if (isAlways) {
      const line = stripped.slice(0, m.index).split('\n').length
      out.push(
        `第 ${line} 行: test.skip(${arg}, …) ⇒ 条件恒真 ⇒ 这条用例被**永久停用**。` +
          '要停用请写成条件式 skip(运行期事实, 理由) —— ' +
          '否则"环境早就能跑了"这条事实会被永久藏起来。',
      )
    }
  }

  // ── R2: 理由不许为空 ────────────────────────────────────────
  //   `test.skip(cond)` 没有第二个实参 ⇒ 读者无法判断它是环境事实还是"懒得跑"。
  const noReasonRe = /\btest\.skip\s*\(\s*[^,()]+\s*\)/g
  while ((m = noReasonRe.exec(stripped)) !== null) {
    const line = stripped.slice(0, m.index).split('\n').length
    out.push(
      `第 ${line} 行: test.skip(cond) 没有写理由 ⇒ ` +
        '读者无法判断它跳过的是"环境事实"还是"懒得跑"。',
    )
  }

  return out
}

/**
 * 去掉注释（只处理 `//` 与 `/* *\/` 两种），保留行号。
 * ⚠️ 目的只是**别把注释里的示例代码当成真的调用**；
 *   字符串字面量里的 `//`（如 URL）会造成误判 —— 但那种情况只会让判据**更严**
 *   （把字符串里的一行误判成注释 ⇒ 漏看真实调用）。
 *   ⇒ 为此额外保护：`http://` 这类 `://` 不当作行注释起点。
 */
export function stripComments(src: string): string {
  let out = ''
  let i = 0
  let inBlock = false
  while (i < src.length) {
    if (inBlock) {
      if (src.startsWith('*/', i)) {
        inBlock = false
        out += ' '
        i += 2
        continue
      }
      out += src[i] === '\n' ? '\n' : ' '
      i++
      continue
    }
    if (src.startsWith('/*', i)) {
      inBlock = true
      out += ' '
      i += 2
      continue
    }
    if (src.startsWith('//', i)) {
      // ⚠️ `://` 不是行注释（URL 里的）⇒ 别把它当注释起点
      const prev = i > 0 ? src[i - 1] : ''
      if (prev === ':') {
        out += src[i]
        i++
        continue
      }
      while (i < src.length && src[i] !== '\n') {
        out += ' '
        i++
      }
      continue
    }
    out += src[i]
    i++
  }
  return out
}

const SCANNED = FILES.map((abs) => ({
  rel: relative(E2E, abs).replace(/\\/g, '/'),
  abs,
  src: readFileSync(abs, 'utf-8'),
}))

const ALL_VIOLATIONS = SCANNED.flatMap((f) =>
  skipDisciplineViolations(f.src).map((v) => `${f.rel}\n    ${v}`),
)

describe('⭐⭐ 浏览器级用例的停用纪律 (4-15)', () => {
  it('R0 扫描器本身有效: 它扫得到用例文件, 且看得见**真的** skip 调用（自证）', () => {
    // ⚠️ S5 前端全量重构: 旧 44 份 spec 已删、新 8 份 spec ⇒ 下限按当前文件数设
    expect(FILES.length, '没扫到任何 e2e 用例文件 —— 扫描路径失效了（守卫会假绿）').toBeGreaterThanOrEqual(8)
    // ⚠️ 扫描器必须能看见**已知的**条件式 skip（否则它可能整体失明）。
    //   这里用「至少有一条用例文件里含 test.skip(」来自证。
    const sawSkipCall = SCANNED.some((f) => /\btest\.skip\s*\(/.test(f.src))
    expect(sawSkipCall, '扫描器没看见任何 test.skip( 调用 ⇒ 它可能整体失明了').toBe(true)
  })

  it('R1+R2 不许「恒真停用 / 整组停用 / 无理由」的 skip', () => {
    expect(
      ALL_VIOLATIONS,
      `\n有 ${ALL_VIOLATIONS.length} 处「停用」写法:\n`
        + `  · 恒真 skip（test.skip(true, …)）= 这条用例被**永久**停用；\n`
        + `    环境修好之后它不会自己回来 ⇒ 覆盖悄悄丢失。\n`
        + `  · describe.skip = 整组零覆盖，却只报成"skipped"。\n`
        + `  · 没有理由的 skip = 读者分不清"环境事实"与"懒得跑"。\n`
        + `  · 正确写法: test.skip(<运行期事实>, '<为什么现在不适用>')。\n`
        + ALL_VIOLATIONS.join('\n'),
    ).toEqual([])
  })

  it('R3 ⭐⭐⭐ 反向自检: 判据本体必须还认得出一份**坏样本**（否则 R1/R2 是装饰）', () => {
    // 坏样本 1: 恒真停用
    const bad1 = skipDisciplineViolations(
      ["test('x', async () => {", '  test.skip(true, \'停用\')', '})'].join('\n'),
    )
    expect(
      bad1.length,
      '判据本体对「test.skip(true, …)」毫无反应 ⇒ R1 是装饰（守卫永远绿，什么都拦不住）',
    ).toBeGreaterThan(0)
    expect(bad1.join(' | ')).toContain('恒真')

    // ⭐⭐ 坏样本 1b: **绕过写法**也必须被挡住（否则守卫只挡最笨的那种）
    for (const sneaky of ['test.skip(!!1, \'停用\')', 'test.skip(ALWAYS, \'停用\')']) {
      const src = ['const ALWAYS = true', "test('x', async () => {", `  ${sneaky}`, '})'].join('\n')
      const v = skipDisciplineViolations(src)
      expect(
        v.length,
        `判据本体对绕过写法「${sneaky}」毫无反应 ⇒ R1 只挡最笨的那种写法`,
      ).toBeGreaterThan(0)
    }

    // 坏样本 2: 整组停用
    const bad2 = skipDisciplineViolations(
      ["test.describe.skip('整组', () => {", "  test('x', async () => {})", '})'].join('\n'),
    )
    expect(bad2.length, '判据本体对「describe.skip」毫无反应 ⇒ R1 是装饰').toBeGreaterThan(0)
    expect(bad2.join(' | ')).toContain('整组')

    // 坏样本 3: 无理由
    const bad3 = skipDisciplineViolations(
      ["test('x', async () => {", '  test.skip(someCondition)', '})'].join('\n'),
    )
    expect(bad3.length, '判据本体对「没有理由的 skip」毫无反应 ⇒ R2 是装饰').toBeGreaterThan(0)

    // ⭐⭐ 反过来: **好样本必须通过** —— 否则这条守卫就是个"见谁杀谁"的空壳。
    const good = skipDisciplineViolations(
      [
        "test('x', async () => {",
        "  test.skip(!RETRIEVAL_OK, '本环境检索不可用 ⇒ 这条不适用')",
        '})',
      ].join('\n'),
    )
    expect(
      good,
      `条件式 skip 被误判了 ⇒ 守卫会逼着人把合法的 skip 写成非法形式:\n${good.join('\n')}`,
    ).toEqual([])
  })
})

/**
 * ============================================================
 * uxv6SpacingGuard.test.ts — 样式层的间距属性只许落刻度值或 0
 * ============================================================
 *
 * 守的性质 (2026-11-21 批次 UX-v6 · 技术总监评审补的纪律):
 *   "样式层里的间距属性只许落刻度值或 0, 其他一律报错（尺寸属性除外）"
 *
 * ⭐⭐ 为什么补这条 (评审驳回的原话):
 *   "你把 2px/5px/22px/72px 这类值原样搬进样式层 = 把纪律违例**换个地方
 *   存起来** —— uxv6StyleLiteralGuard 只查行高/时长/字号, 不查间距 ⇒ 这些值
 *   搬进去之后没有任何东西会拦它们, 而且下次有人改刻度会漏改一半。"
 *
 * ⭐ 三条口径:
 *   ① **盒子间距** (margin、padding、gap 三族) 的 px 字面量只许是刻度值或 0;
 *      等距时取**更紧**的一侧 (收紧不会把版面挤破, 放宽可能让窄容器换行)。
 *   ② **尺寸属性** (width/height/minWidth/minHeight/maxWidth) 保留 px ——
 *      它们不是"元素之间的留白", 不参与间距刻度。
 *   ③ **真正不能动的**逐条登记在 EXCEPTIONS 里, 写明理由 ——
 *      不许无声无息地留 (登记 = 可见, 可复查)。
 *
 * ⭐ 为什么 var() 引用不受管:
 *   `var(--space-*)` 是**刻度本身** (tokens.css 是唯一出处) ⇒ 它当然合规。
 *   本守卫只管**字面量**。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const STYLES = join(__dirname, '..', 'src', 'styles')

/** 刻度 (技术总监点名的那一档)。 */
const SCALE = new Set([0, 4, 8, 12, 16, 24, 32, 48])

/** 盒子间距属性。 */
const SPACING_PROPS = new Set([
  'margin', 'marginTop', 'marginRight', 'marginBottom', 'marginLeft',
  'marginBlock', 'marginBlockStart', 'marginBlockEnd', 'marginInline', 'marginInlineStart', 'marginInlineEnd',
  'padding', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
  'paddingBlock', 'paddingBlockStart', 'paddingBlockEnd', 'paddingInline', 'paddingInlineStart', 'paddingInlineEnd',
  'gap', 'rowGap', 'columnGap',
])

/**
 * 例外登记: 逐条写清"为什么这个值不能动"。
 * key = `<文件相对 styles/>:<选择器>:<属性>:<值>`
 */
const EXCEPTIONS: Record<string, string> = {
  'office.css:.office-nameplate:gap:1px':
    '办公室名牌: 名牌是"名字 + 状态"两行, 1px 是**发丝线级**的行距 —— 改成 0 会让两行粘在一起, 改成 4px 会把名牌撑高一倍 (名牌高度参与工位排布)。⇒ 保留 1px',
  'shell.css:.msgdock-sr:margin:-1px':
    '仅供读屏的视觉隐藏元素: 经典的 "1px 负边距藏起来但保留可聚焦" 写法 ⇒ 改成 0 会让它在页面上露 1px',
  'views/chat.css:.rail-box-fs--fs-xs-p-1px-6px-br-radius-xs-c-secondary-ws-nowrap:padding:1px 4px':
    '链路带上的小标签: 1px 垂直内边距让它**刚好**是 1px 描边的高度 (12px 字号 + 1px×2 = 14px) ⇒ 改成 0 会变成 12px, 与相邻 1px 描边错开',
  'views/chat.css:.tp-detail-row:padding:1px 0':
    '思考详情的键值行: 1px 垂直内边距是**行与行之间**的最小呼吸 (每行都有值, 0 会连成一片) ⇒ 保留',
  'views/chat.css:.tp-prob-row:padding:1px 0':
    '概率分布的行: 同上 (一行一个概率条, 0 会让相邻两行的条贴在一起) ⇒ 保留',
  'views/employees.css:.employees-roster-chip:padding:1px 4px':
    '花名册的能力标签: 1px 垂直内边距让它与 1px 描边对齐 (12px 字号 + 1px×2 = 14px) ⇒ 改成 0 会与描边错开',
}

function cssFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) out.push(...cssFiles(p))
    else if (name.endsWith('.css')) out.push(p)
  }
  return out
}

function stripComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
}

function norm(s: string): string {
  return s.replace(/\s+/g, ' ').trim()
}

interface Offender {
  key: string
  file: string
  selector: string
  prop: string
  value: string
  bad: string
}

/** 扫出所有"间距属性的非刻度 px 字面量"。 */
function scan(): Offender[] {
  const out: Offender[] = []
  for (const abs of cssFiles(STYLES)) {
    const rel = relative(STYLES, abs).replace(/\\/g, '/')
    const css = stripComments(readFileSync(abs, 'utf8'))
    const ruleRe = /([^{}]+)\{([^{}]*)\}/g
    let rm: RegExpExecArray | null
    while ((rm = ruleRe.exec(css)) !== null) {
      const selector = norm(rm[1])
      if (selector.startsWith('@')) continue
      for (const dm of rm[2].matchAll(/([-a-zA-Z]+)\s*:\s*([^;]+)/g)) {
        const prop = dm[1]
        if (!SPACING_PROPS.has(prop)) continue
        const value = dm[2].trim()
        if (/var\(/.test(value)) continue
        for (const tok of value.match(/-?\d+(?:\.\d+)?px\b/g) ?? []) {
          const n = Number(tok.replace('px', ''))
          if (SCALE.has(Math.abs(n))) continue
          out.push({
            key: `${rel}:${selector}:${prop}:${value}`,
            file: rel,
            selector,
            prop,
            value,
            bad: tok,
          })
        }
      }
    }
  }
  return out
}

const OFFENDERS = scan()

describe('⭐⭐⭐ 样式层的间距属性只许落刻度值或 0 (UX-v6 评审补的纪律)', () => {
  it('扫描器本身有效: 它看得见间距声明, 也看得见非刻度值', () => {
    const sample = '.a { padding: 22px; } .b { gap: 6px; } .c { padding: var(--space-3); } .d { width: 1100px; }'
    const found = scanText(sample)
    expect(found.map((f) => f.bad).sort()).toEqual(['22px', '6px'])
  })

  it('⭐⭐⭐ 样式层没有"非刻度且未登记"的间距字面量', () => {
    const bad = OFFENDERS.filter((o) => !(o.key in EXCEPTIONS))
    expect(
      bad,
      `这些间距声明用了刻度外的值, 又没有登记例外:\n`
        + bad.map((o) => `  ${o.file}  ${o.selector}  { ${o.prop}: ${o.value}; }  ← ${o.bad}`).join('\n')
        + '\n  ⇒ 修法二选一: ① 归位到刻度 (0/4/8/12/16/24/32/48);'
        + '\n  ② 确实不能动 ⇒ 在 EXCEPTIONS 里逐条登记并写清理由。',
    ).toEqual([])
  })

  it('⭐ 登记的例外每条都要有理由 (空理由 = 无效登记)', () => {
    const empty = Object.entries(EXCEPTIONS)
      .filter(([, reason]) => !reason || reason.trim().length < 10)
      .map(([k]) => k)
    expect(empty, '这些例外没写理由').toEqual([])
  })

  it('⭐ 登记的例外不许悬空 (登记的站点必须真的还在, 否则登记失效)', () => {
    const present = new Set(OFFENDERS.map((o) => o.key))
    const stale = Object.keys(EXCEPTIONS).filter((k) => !present.has(k))
    expect(
      stale,
      `这些例外登记指向的声明已经不存在了:\n  ${stale.join('\n  ')}\n`
        + '  ⇒ 登记失效 = 那个值要么已经归位 (该删登记), 要么已经变了 (该改登记)。',
    ).toEqual([])
  })
})

/** 给自检用: 扫一段 CSS 文本。 */
function scanText(css: string): { bad: string }[] {
  const out: { bad: string }[] = []
  const ruleRe = /([^{}]+)\{([^{}]*)\}/g
  let rm: RegExpExecArray | null
  while ((rm = ruleRe.exec(css)) !== null) {
    for (const dm of rm[2].matchAll(/([-a-zA-Z]+)\s*:\s*([^;]+)/g)) {
      const prop = dm[1]
      if (!SPACING_PROPS.has(prop)) continue
      const value = dm[2].trim()
      if (/var\(/.test(value)) continue
      for (const tok of value.match(/-?\d+(?:\.\d+)?px\b/g) ?? []) {
        const n = Number(tok.replace('px', ''))
        if (SCALE.has(Math.abs(n))) continue
        out.push({ bad: tok })
      }
    }
  }
  return out
}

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

/**
 * 刻度 = tokens.css 的 `--space-*` 一族 (加 0)。
 *
 * ⚠️ 含 20 与 40 (--space-5 / --space-10): 这两档是仓库自己的刻度值,
 *   把它们排除在外 ⇒ 样式层里合法的 `20px` 会被误判成违规, 而硬套到 16px
 *   又是白白损失 4px (2026-11-21 实测: 首轮归位把 20px 舍成 16px、40px 舍成 32px)。
 */
const SCALE = new Set([0, 4, 8, 12, 16, 20, 24, 32, 40, 48])

/**
 * 盒子间距属性。
 *
 * ⚠️⚠️ 必须用 CSS 的 **kebab-case** 写法:
 *   属性名写成 camelCase (marginBottom) 时, `margin-bottom: 6px` **匹配不上**
 *   ⇒ 那些声明整条漏过去, 守卫变成"半瞎的绿灯"
 *   (2026-11-21 实测: 首轮守卫放过了 20 余处 margin- 与 padding- 系列的声明)。
 */
const SPACING_PROPS = new Set([
  'margin', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
  'margin-block', 'margin-block-start', 'margin-block-end', 'margin-inline', 'margin-inline-start', 'margin-inline-end',
  'padding', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left',
  'padding-block', 'padding-block-start', 'padding-block-end', 'padding-inline', 'padding-inline-start', 'padding-inline-end',
  'gap', 'row-gap', 'column-gap',
])

/**
 * 例外登记: 逐条写清"为什么这个值不能动"。
 * key = `<文件相对 styles/>:<选择器>:<属性>:<值>`
 *
 * ⚠️ 值里含 `var(--space-1)` 的条目: 那是归位后的写法 (1px 发丝线保留,
 *   另一档归到刻度) ⇒ 登记时要用**归位后**的值, 否则这条登记会判成"悬空"。
 */
const EXCEPTIONS: Record<string, string> = {
  'office.css:.office-nameplate:gap:1px':
    '办公室名牌: 名牌是"名字 + 状态"两行, 1px 是**发丝线级**的行距 —— 改成 0 会让两行粘在一起, 改成 4px 会把名牌撑高一倍 (名牌高度参与工位排布) ⇒ 保留 1px',
  'office.css:.office-drawer-duties:padding-left:1.2em':
    '抽屉里的职责列表是**缩进**: 1.2em 是"一个半字符"的语义缩进, 跟着字号走才是对的 (写死 px 会在大字号下缩进不够) ⇒ 相对单位保留',
  'shell.css:.msgdock-sr:margin:-1px':
    '仅供读屏的视觉隐藏元素: 经典的 "1px 负边距藏起来但保留可聚焦" 写法 ⇒ 改成 0 会让它在页面上露 1px',
  'tokens.css:.dispatch-flow span:margin-top:-2.5px':
    '交接流动条的小圆点: -2.5px 是把它**从行盒里提上来**半像素的居中微调 (圆点是 inline, 行盒比它高) ⇒ 改成 0 会让三个点整体下沉半像素',
  'views/app.css:.app-block--d-flex-jc-center-pt-120:padding-top:120px':
    '首屏懒加载占位的**让位高度**: 120px 是"把加载指示器推到视觉中线附近"的位移, 不是元素之间的间距 ⇒ 刻度表里没有对应档, 硬套到 48px 会让占位跑到顶���',
  'views/chat.css:.rail-box-fs--fs-xs-p-1px-6px-br-radius-xs-c-secondary-ws-nowrap:padding:1px var(--space-1)':
    '链路带上的小标签: 1px 垂直内边距让它**刚好**是 1px 描边的高度 (12px 字号 + 1px×2 = 14px) ⇒ 改成 0 会变成 12px, 与相邻 1px 描边错开',
  'views/chat.css:.tp-detail-row:padding:1px 0':
    '思考详情的键值行: 1px 垂直内边距是**行与行之间**的最小呼吸 (每行都有值, 0 会连成一片) ⇒ 保留',
  'views/chat.css:.tp-prob-row:padding:1px 0':
    '概率分布的行: 同上 (一行一个概率条, 0 会让相邻两行的条贴在一起) ⇒ 保留',
  'views/employees.css:.employees-roster-chip:padding:1px var(--space-1)':
    '花名册的能力标签: 1px 垂直内边距让它与 1px 描边对齐 (12px 字号 + 1px×2 = 14px) ⇒ 改成 0 会与描边错开',
  'views/knowledge.css:.gdrawer-block--d-flex-jc-center-pt-80:padding-top:80px':
    '知识图谱抽屉的**让位高度**: 80px 是"把内容推到抽屉上部、下面留空"的位移, 不是间距 ⇒ 刻度表里没有对应档, 硬套到 48px 会让内容上移一大截',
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

/**
 * 一条间距声明里"不合规"的取值。
 *
 * ⭐ var() 引用要先摘掉: `--space-1` 这个 token 名里带数字,
 *   不摘的话会把 "1" 当成一个 px 字面量 ⇒ 误报。
 * ⭐ 相对单位 (em/rem/%) 也算不合规: 间距的刻度是 px 基准的,
 *   相对单位不是刻度值 ⇒ 要么归位, 要么登记例外。
 */
function offendersIn(value: string): string[] {
  const withoutVars = value.replace(/var\([^)]*\)/g, 'var')
  const out: string[] = []
  for (const tok of withoutVars.match(/-?\d+(?:\.\d+)?(?:px|em|rem|%)?\b/g) ?? []) {
    if (tok === '0') continue
    const unit = /[a-z%]+$/.exec(tok)?.[0] ?? 'px'
    if (unit !== 'px') { out.push(tok); continue }
    const n = Number(tok.replace('px', ''))
    if (SCALE.has(Math.abs(n))) continue
    out.push(tok)
  }
  return out
}

/** 扫出所有"间距属性的非刻度字面量"。 */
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
        const bad = offendersIn(value)
        if (!bad.length) continue
        out.push({
          key: `${rel}:${selector}:${prop}:${value}`,
          file: rel,
          selector,
          prop,
          value,
          bad: bad.join(' '),
        })
      }
    }
  }
  return out
}

const OFFENDERS = scan()

describe('⭐⭐⭐ 样式层的间距属性只许落刻度值或 0 (UX-v6 评审补的纪律)', () => {
  it('扫描器本身有效: 它看得见间距声明, 也看得见非刻度值', () => {
    // ⚠️ 样本里**必须带 kebab-case 的属性** (margin-bottom / padding-left):
    //   只测 `padding` / `gap` 的话, 属性名清单写成 camelCase 也能过 ——
    //   而那样 `margin-bottom: 22px` 会整条漏过去 (守卫半瞎)。
    // ⚠️ 还要测"值里带 var() 的声明" (padding: 1px var(--space-1)):
    //   var() 里的 token 名带数字, 不摘掉就会把 "1" 当成 px 字面量。
    const sample = [
      '.a { padding: 22px; }',
      '.b { gap: 6px; }',
      '.c { padding: var(--space-3); }',
      '.d { width: 1100px; }',
      '.e { margin-bottom: 22px; }',
      '.f { padding-left: 6px; }',
      '.g { padding: 1px var(--space-1); }',
      '.h { padding-left: 1.2em; }',
    ].join('\n')
    const found = scanText(sample)
    expect(found.map((f) => f.bad).sort()).toEqual(['1.2em', '1px', '22px', '22px', '6px', '6px'])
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
      for (const bad of offendersIn(dm[2].trim())) out.push({ bad })
    }
  }
  return out
}

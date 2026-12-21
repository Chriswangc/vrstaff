/**
 * ============================================================
 * 禁值扫描 + 单主题形态守卫 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ⭐ 这个文件是**设计决策的可执行形式**。计划里写下的每条禁令, 在这里
 *   变成一条会红的断言 —— 否则"下次有人顺手加个分支"没有任何东西拦他。
 *
 * ⭐⭐ 2026-10-29: 从「品牌双主题」改为**单主题** (没有第二档, 也就没有"两档必须
 *   对齐"的维护面)。推翻记录: specs/ia-restyle-spec.md。
 * ⭐⭐ 2026-12-21 DocCRM 对齐 (specs/doccrm-alignment-refactor-spec.md §6.8, 决策 18–21):
 *   颜色 / 字体 / 圆角 / 字号 / 间距 / 断点按 DocCRM 重钉, token 名沿用。
 *   旧值 (#0D7480 主色 / 6-8-12 圆角 / 32px 留白) 随之退场, 下面的断言换成新契约。
 *
 * 硬规则:
 *   1. 禁值: #3B82F6 (Tailwind blue-500) 与 #6366F1, **含 rgb/rgba 三元组形式**
 *   2. ⭐ **单主题形态**: tokens.css **没有** [data-theme="dark"] 块;
 *      没有 data-theme 属性 / vrstaff_theme 持久化 / darkAlgorithm
 *      —— 有第二档就会回来, 而"回来"的成本是**两档必须对齐**的维护面
 *   3. 裸 hex: UI 组件里不出现裸 hex (色值唯一出处是 tokens.css)
 *   4. 强调色身份: --brand = #1769E0 (DocCRM brand), 工厂 colorPrimary 与 token 表同源;
 *      带文字的动作面 hover/active **加深** (--brand-hover 白字只有 3.5:1, 只作图形)
 *   5. 单主题四纪律: 发丝边实色 / 凹陷面更深 / 状态色过 3:1 / 圆角三档 5·9·16
 *   6. 语义色 = TDesign 默认调色板 (图形档 -5 / 文字档 -7); Agent 紫 / 检索青 是
 *      VRstaff 自有强调色, 不随 DocCRM 对齐改动
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) {
      if (name === 'node_modules' || name === 'dist') continue
      walk(p, out)
    } else if (/\.(ts|tsx|css|html)$/.test(name)) {
      out.push(p)
    }
  }
  return out
}

const FILES = walk(SRC)

/**
 * 剥掉注释后再扫描。
 *
 * ⭐ 为什么必须剥: 文档里经常要写明"这个值已被移除"。不剥的话, 守卫会在
 *   自己的解释性注释上报红, 逼着人把解释删掉。
 */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

/** 读出所有源码(已剥注释), 便于一次性扫描 */
function allSource(): { path: string; text: string }[] {
  return FILES.map((p) => ({
    path: p.slice(SRC.length + 1).replace(/\\/g, '/'),
    text: stripComments(readFileSync(p, 'utf8')),
  }))
}

/**
 * 允许出现裸 hex 的文件, 以及**为什么**。
 * ⭐ 每一条都必须写清理由。加白名单而不写理由, 它就会退化成垃圾桶。
 */
const ALLOWED_HEX_FILES = new Set<string>([
  // 生成物: tokens.css 的投影 (同步性由 tokensGenSync.test.ts 守卫)
  'theme/tokens.gen.ts',
  // DocumentPreview 的 hex 作用于用户自己的文档, 不是我们的界面
  'components/DocumentPreview.tsx',
])

const CSS = readFileSync(join(SRC, 'styles', 'tokens.css'), 'utf8')
const CSS_STRIPPED = stripComments(CSS)

/** 从指定块里取 token 值 (首个命中) */
function tokenIn(block: string, name: string): string | undefined {
  const m = block.match(new RegExp(`--${name}:\\s*([^;]+);`))
  return m ? m[1].trim() : undefined
}

/** :root 块文本 */
const ROOT_BLOCK = (() => {
  const m = CSS_STRIPPED.match(/:root\s*\{([^{}]*)\}/)
  if (!m) throw new Error('tokens.css 没有 :root 块')
  return m[1]
})()

describe('禁值扫描', () => {
  it('扫到了文件(否则下面的断言全是空跑, 会假绿)', () => {
    expect(FILES.length).toBeGreaterThan(10)
  })

  it('源码里不再有 #3B82F6 (Tailwind blue-500)', () => {
    const hits = allSource().filter((f) => /#3B82F6/i.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('源码里不再有 #6366F1 (蓝紫渐变另一端)', () => {
    const hits = allSource().filter((f) => /#6366F1/i.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('⭐ 被禁 hex 的 RGB 三元组形式也被禁 (rgba/rgb)', () => {
    const BANNED = [
      /rgba?\(\s*59,\s*130,\s*246/,
      /rgba?\(\s*99,\s*102,\s*241/,
    ]
    for (const pattern of BANNED) {
      const hits = allSource().filter((f) => pattern.test(f.text))
      expect(hits.map((h) => h.path), pattern.source).toEqual([])
    }
  })

  it('不再有品牌渐变 token(蓝紫渐变 = AI 生成的标志特征)', () => {
    const hits = allSource().filter((f) => /--brand-gradient/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('不再有 darkComponents 表(双主题走工厂, 不走两张不对称组件表)', () => {
    const hits = allSource().filter((f) => /darkComponents/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('⭐ UI 组件里不残留裸 hex(图表/图谱走 cssToken 读 token)', () => {
    const HEX = /#[0-9A-Fa-f]{6}\b/g
    const offenders = allSource()
      .filter((f) => !f.path.endsWith('styles/tokens.css') && !f.path.includes('/tests/'))
      .filter((f) => !ALLOWED_HEX_FILES.has(f.path))
      .map((f) => {
        const cleaned = f.text
          .split('\n')
          .filter((line) => !line.includes('cssToken('))
          .join('\n')
        const found = cleaned.match(HEX)
        return found ? `${f.path}: ${[...new Set(found)].join(', ')}` : null
      })
      .filter(Boolean)
    expect(offenders, offenders?.join(' | ')).toEqual([])
  })
})

describe('⭐ 单主题形态 (2026-10-29)', () => {
  it('tokens.css **没有** [data-theme="dark"] 覆盖块', () => {
    const count = (CSS_STRIPPED.match(/\[data-theme="dark"\]\s*\{/g) || []).length
    expect(
      count,
      `tokens.css 里还有 ${count} 个 [data-theme="dark"] 块 —— 第二档回来了, ` +
        '而"两档必须对齐"正是单主题化要消掉的那份维护面',
    ).toBe(0)
  })

  it('⭐ 全站不再有 data-theme 属性 (只有一档 ⇒ 没有"当前是哪档"这件事)', () => {
    const hits = allSource().filter((f) => /dataset\.theme|data-theme=/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('⭐ 全站不再有 vrstaff_theme 持久化 (没有第二档就没有"记住用户选的那档")', () => {
    const hits = allSource().filter((f) => /vrstaff_theme/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('⭐ index.html 没有首帧防闪烁脚本 (单主题没有闪的成因)', () => {
    const html = readFileSync(join(SRC, '..', 'index.html'), 'utf8')
    // ⚠️ 必须先剥 HTML 注释再扫: index.html 的文件头注释**故意**写明了
    //   "没有 vrstaff_theme / 没有 data-theme"(说明它们被移除了) ——
    //   不剥就会在自己的解释性注释上报红, 逼着人把解释删掉。
    const bare = html.replace(/<!--[\s\S]*?-->/g, '')
    expect(bare).not.toMatch(/vrstaff_theme/)
    expect(bare).not.toMatch(/data-theme/)
    expect(bare).not.toMatch(/dataset\.theme/)
  })

  it('⭐ 主题 store 已退场 (它只服务于"切换")', () => {
    const exists = readdirSync(join(SRC, 'stores')).includes('theme.ts')
    expect(
      exists,
      'stores/theme.ts 还在 —— 单主题下它是一个"永远不变"的 store, 只会引人以为还能切主题',
    ).toBe(false)
  })

  it('⭐ antdTheme 只有 defaultAlgorithm, 没有 darkAlgorithm', () => {
    const factory = stripComments(readFileSync(join(SRC, 'theme', 'antdTheme.ts'), 'utf8'))
    expect(factory).toMatch(/export function buildThemeConfig\(\)/)
    expect(factory).toMatch(/defaultAlgorithm/)
    expect(factory).not.toMatch(/darkAlgorithm/)
  })

  it('单档 color-scheme (滚动条/表单控件的原生渲染)', () => {
    expect(ROOT_BLOCK).toMatch(/color-scheme:\s*light/)
  })
})

describe('强调色身份', () => {
  // ⭐ 2026-12-21 DocCRM 对齐: 主色 = DocCRM brand #1769E0; 动作按钮的 hover/active
  //   取**加深**的 #1458C0 / #104793 (DocCRM 的 --crm-brand-action-*), 不是调色板里
  //   浅一档的 --brand-hover —— 它上面放白字只有 3.5:1。
  it('tokens.css 主色是冷灰工作台的克制蓝 #1F5FCC', () => {
    expect(tokenIn(ROOT_BLOCK, 'brand')).toMatch(/^#1F5FCC$/i)
  })

  it('主色三档: hover 浅一档 (只作图形) / active·pressed 加深 (动作面)', () => {
    expect(tokenIn(ROOT_BLOCK, 'brand-hover')).toMatch(/^#2B78E4$/i)
    expect(tokenIn(ROOT_BLOCK, 'brand-active')).toMatch(/^#194EA8$/i)
    expect(tokenIn(ROOT_BLOCK, 'brand-pressed')).toMatch(/^#143F87$/i)
    // 链接文字 = 加深档 (DocCRM 的 --td-text-color-link 同款)
    expect(tokenIn(ROOT_BLOCK, 'brand-text')).toMatch(/^#194EA8$/i)
    // 品牌浅底 (浅底标签 / 选中行 / 菜单激活项): 文字档在它上面 ≥ 5.8:1
    expect(tokenIn(ROOT_BLOCK, 'brand-light')).toMatch(/^#EAF1FB$/i)
  })

  it('antdTheme 的 colorPrimary 从 token 表派生(单一真相源)', () => {
    const factory = readFileSync(join(SRC, 'theme', 'antdTheme.ts'), 'utf8')
    expect(stripComments(factory)).toMatch(/colorPrimary:\s*t\.brand\b/)
  })

  it('⭐⭐ 动作按钮的 hover/active 不许用 --brand-hover (它上面放白字只有 3.5:1)', () => {
    const factory = stripComments(readFileSync(join(SRC, 'theme', 'antdTheme.ts'), 'utf8'))
    expect(factory).toMatch(/primaryHoverBg:\s*t\.brandActive\b/)
    expect(factory).toMatch(/primaryActiveBg:\s*t\.brandPressed\b/)
    expect(factory).not.toMatch(/primary(Hover|Active)Bg:\s*t\.brandHover\b/)
  })

  it('语义色 = TDesign 默认调色板: 图形档 -5 / 文字档 -7', () => {
    expect(tokenIn(ROOT_BLOCK, 'risk-safe')).toMatch(/^#2BA471$/i)
    expect(tokenIn(ROOT_BLOCK, 'risk-safe-text')).toMatch(/^#006C45$/i)
    expect(tokenIn(ROOT_BLOCK, 'risk-review')).toMatch(/^#E37318$/i)
    expect(tokenIn(ROOT_BLOCK, 'risk-review-text')).toMatch(/^#954500$/i)
    expect(tokenIn(ROOT_BLOCK, 'risk-warn')).toMatch(/^#D54941$/i)
    expect(tokenIn(ROOT_BLOCK, 'risk-warn-text')).toMatch(/^#AD352F$/i)
    expect(tokenIn(ROOT_BLOCK, 'risk-off')).toMatch(/^#757575$/i)
    // --success/--warning/--danger 全仓直接作小字文字色 ⇒ 它们必须就是文字档
    expect(tokenIn(ROOT_BLOCK, 'success')).toBe(tokenIn(ROOT_BLOCK, 'risk-safe-text'))
    expect(tokenIn(ROOT_BLOCK, 'warning')).toBe(tokenIn(ROOT_BLOCK, 'risk-review-text'))
    expect(tokenIn(ROOT_BLOCK, 'danger')).toBe(tokenIn(ROOT_BLOCK, 'risk-warn-text'))
  })

  it('紫色退出主要界面: Agent 与兼容别名统一为检索青', () => {
    expect(tokenIn(ROOT_BLOCK, 'agent-accent')).toMatch(/^#246B75$/i)
    expect(tokenIn(ROOT_BLOCK, 'accent-violet')).toBe(tokenIn(ROOT_BLOCK, 'agent-accent'))
    expect(tokenIn(ROOT_BLOCK, 'brand-secondary')).toMatch(/^#2F8791$/i)
    expect(tokenIn(ROOT_BLOCK, 'accent-cyan')).toBeTruthy()
    // 文字档必须与图形档是**两个值** —— 同值就意味着有人把图形色当文字色用了
    expect(tokenIn(ROOT_BLOCK, 'accent-cyan')).not.toBe(tokenIn(ROOT_BLOCK, 'brand-secondary'))
  })
})

describe('辉光只作状态编码', () => {
  it('辉光 token 只有 pending 一种', () => {
    // ⭐ 2026-12-16 S5: 虚拟办公室退役 ⇒ live 态与 `--glow-live` 一起删除；
    //   S6: 旧 StatusDot 组件退役 (无人引用) ⇒ `--glow-running` / `--glow-danger`
    //   与它们的状态环规则一起删除 (deadTokenGuard 证明无消费点)。
    //   辉光仍是**封闭枚举**且只服务状态环。
    const glowTokens = [...CSS.matchAll(/--glow-([a-z-]+):/g)].map((m) => m[1])
    expect([...new Set(glowTokens)].sort()).toEqual(['pending'])
  })

  it('辉光 token 只被 status-ring-* 类消费', () => {
    const ruleRe = /([^{}]+)\{([^{}]*)\}/g
    const offenders: string[] = []
    let m: RegExpExecArray | null
    while ((m = ruleRe.exec(CSS_STRIPPED)) !== null) {
      const [, selector, body] = m
      if (selector.includes('@')) continue
      if (/var\(--glow-/.test(body) && !selector.includes('status-ring-')) {
        offenders.push(selector.trim().replace(/\s+/g, ' '))
      }
    }
    expect(offenders, `这些规则在不该的地方用了辉光: ${offenders.join(' | ')}`).toEqual([])
  })
})

describe('单主题四纪律 (tokens.css 文件头声明的)', () => {
  function luminance(hex: string): number {
    const h = hex.replace('#', '')
    const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
    const lin = (v: number) => (v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
  }

  it('纪律 1: 发丝边都是实色 hex (不是半透明叠底)', () => {
    for (const name of ['border-subtle', 'border-default', 'border-strong']) {
      const v = tokenIn(ROOT_BLOCK, name)
      expect(v, `--${name}=${v} 必须是实色 hex`).toMatch(/^#[0-9A-Fa-f]{6}$/)
    }
  })

  it('纪律 2: 凹陷面比卡片深 (bg-hover < bg-subtle)', () => {
    const hover = luminance(tokenIn(ROOT_BLOCK, 'bg-hover')!)
    const subtle = luminance(tokenIn(ROOT_BLOCK, 'bg-subtle')!)
    expect(hover, 'bg-hover 必须比 bg-subtle 深').toBeLessThan(subtle)
  })

  it('纪律 3: 状态色在自己的面板底上过 3:1 (图形 AA 下限)', () => {
    for (const name of ['success', 'warning', 'danger']) {
      const fg = tokenIn(ROOT_BLOCK, name)!
      const bg = tokenIn(ROOT_BLOCK, 'bg-canvas')!
      const norm = Math.max(luminance(fg), luminance(bg))
      const r2 = (norm + 0.05) / (Math.min(luminance(fg), luminance(bg)) + 0.05)
      expect(
        r2,
        `状态色 ${fg} on ${bg} 只有 ${r2.toFixed(2)}:1, 低于 3:1`,
      ).toBeGreaterThanOrEqual(3)
    }
  })

  it('纪律 4: 圆角三档 = 标签 4 / 控件 6–8 / 卡片 12, 没有 xl 档', () => {
    expect(tokenIn(ROOT_BLOCK, 'radius-xs')).toBe('4px')
    expect(tokenIn(ROOT_BLOCK, 'radius-sm')).toBe('6px')
    expect(tokenIn(ROOT_BLOCK, 'radius-md')).toBe('8px')
    expect(tokenIn(ROOT_BLOCK, 'radius-lg')).toBe('12px')
    // 三档就是全部: 谁再加一档 xl, 这条立刻红。
    expect(tokenIn(ROOT_BLOCK, 'radius-xl')).toBeUndefined()
  })

  it('⭐ 页面留白 = 24px 28px (DocCRM); 卡片留白**不再有独立 token** (走 --space-* 刻度)', () => {
    expect(tokenIn(ROOT_BLOCK, 'page-padding')).toBe('24px 28px')
    //   留白若有两个真相源(刻度 + 语义 token), 迟早只改一个 ⇒ 卡片留白一律走 --space-*。
    expect(tokenIn(ROOT_BLOCK, 'card-padding')).toBeUndefined()
  })

  it('⭐ 字体栈以自托管的 Noto Sans SC 打头 (DocCRM 字体), 不再引 Instrument Sans / Inter', () => {
    expect(tokenIn(ROOT_BLOCK, 'font-body')).toMatch(/^'Noto Sans SC Variable', 'Noto Sans SC', -apple-system/)
    expect(tokenIn(ROOT_BLOCK, 'font-display')).toMatch(/^'Noto Sans SC Variable', 'Noto Sans SC', -apple-system/)
    const main = stripComments(readFileSync(join(SRC, 'main.tsx'), 'utf8'))
    expect(main).not.toMatch(/instrument-sans|fontsource-variable\/inter/)
    expect(main).toMatch(/@fontsource-variable\/noto-sans-sc/)
  })

  it('⭐ 间距 token 的下标 × 4 = 像素值; 32px 档 (下标 8) 已退场', () => {
    // 刻度本体 (4/8/…/60/64) 由 uxv6SpacingGuard 守; 这里守的是 token 名与值不漂移
    // (下标就是 px ÷ 4: --space-7 必须是 28px), 以及 32 不许回来。
    const steps = [...ROOT_BLOCK.matchAll(/--space-(\d+):\s*(\d+)px;/g)]
    expect(steps.length).toBeGreaterThanOrEqual(8)
    for (const [, idx, px] of steps) {
      expect(Number(px), `--space-${idx} 应为 ${Number(idx) * 4}px`).toBe(Number(idx) * 4)
    }
    expect(tokenIn(ROOT_BLOCK, 'space-8')).toBeUndefined()
  })
})

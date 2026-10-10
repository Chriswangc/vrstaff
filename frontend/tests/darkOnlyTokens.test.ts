/**
 * ============================================================
 * 禁值扫描: 暗色单主题 + 冷蓝强调色 (前端重构 P0)
 * ============================================================
 *
 * ⭐ 这个文件是**设计决策的可执行形式**。计划里写下的每条禁令, 在这里
 *   变成一条会红的断言 —— 否则"下次有人顺手加个亮色分支"没有任何东西拦他。
 *
 * 三条硬规则:
 *   1. 源码里不得再出现 #3B82F6 (它字面上就是 Tailwind blue-500,
 *      规范点名的"懒默认"; 我们换成了 #4C82D6)
 *   2. 源码里不得再出现 #6366F1 及其构成的蓝紫渐变 (规范明令禁的组合)
 *   3. 不得存在 lightComponents / [data-theme="light"] 分支 —— 暗色是唯一主题
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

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
 * ⭐ 为什么必须剥: 文档里**经常要写明"这个值已被移除"**(例如
 *   "刻意避开 #3B82F6")。不剥的话, 守卫会在自己的解释性注释上报红,
 *   逼着人把解释删掉 —— 那是把守卫变成负担, 不是保护。
 */
function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

/** 读出所有源码(已剥注释), 便于一次性扫描 */
function allSource(): { path: string; text: string }[] {
  return FILES.map((p) => ({
    path: relative(SRC, p).replace(/\\/g, '/'),
    text: stripComments(readFileSync(p, 'utf8')),
  }))
}

/**
 * 允许出现裸 hex 的文件, 以及**为什么**。
 *
 * ⭐ 每一条都必须写清理由。加白名单而不写理由, 它就会退化成"这里我不想管"
 *    的垃圾桶, 三条之后没人再看得懂哪些是有意的。
 */
const ALLOWED_HEX_FILES = new Set<string>([
  // tokens.gen.ts 是生成物: scripts/gen-tokens.mjs 从 tokens.css 的 :root 块
  // 派生, 供 AntD ConfigProvider (theme.token 读不到 CSS var) 消费。值唯一
  // 出处仍是 tokens.css, 生成物只是投影 —— 同步性由 tokensGenSync.test.ts 守卫。
  'theme/tokens.gen.ts',
  // DocumentPreview 里的 hex 在一段注入到预览区的 CSS 字符串里, 作用对象是
  // **用户自己的文档**(docx 转出的表格/正文), 不是我们的界面。把它 token 化
  // 反而会让用户文档染上产品皮肤。
  'components/DocumentPreview.tsx',
])

describe('暗色单主题 · 禁值扫描', () => {
  it('扫到了文件(否则下面的断言全是空跑, 会假绿)', () => {
    expect(FILES.length).toBeGreaterThan(10)
  })

  it('源码里不再有 #3B82F6 (Tailwind blue-500)', () => {
    const hits = allSource().filter((f) => /#3B82F6/i.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('源码里不再有 #6366F1 (蓝紫渐变的另一端, 规范明令禁的组合)', () => {
    const hits = allSource().filter((f) => /#6366F1/i.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('⭐ 源码里不再有被禁 hex 的 RGB 三元组形式 (rgba/rgb)', () => {
    // ⚠️ 守卫缺口补丁 (SPEC Phase 6-1 / §3.3 教训): TraceRail 曾写
    //   rgba(59, 130, 246, 0.10) —— 就是 #3B82F6 的 10% 透明形式。
    //   上面两条只扫 hex 字面量, rgba 三元组形式命中不了。
    //   禁 RGB 三元组才算把这两个值真正禁掉。
    // stripComments 已剥掉 // 与块注释: 解释性注释里提到这些值不会误报。
    const BANNED = [
      /rgba?\(\s*59,\s*130,\s*246/, // #3B82F6 (Tailwind blue-500)
      /rgba?\(\s*99,\s*102,\s*241/, // #6366F1 (蓝紫渐变另一端)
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

  it('不再有 lightComponents 表', () => {
    const hits = allSource().filter((f) => /lightComponents/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('不再有 [data-theme="light"] 选择器分支', () => {
    const hits = allSource().filter((f) => /data-theme\s*=\s*["']light["']/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('不再有主题切换按钮文案残留', () => {
    // LeftNav 原本有"浅色主题 / 深色主题"切换按钮, 暗色单主题下它无意义
    const hits = allSource().filter((f) => /浅色主题|深色主题/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('不再把主题**持久化**(暗色是常量, 持久化只会留下脏值)', () => {
    // ⚠️ 只禁**写入**。stores/theme.ts 里那次 removeItem 是**主动清理**
    //    历史脏值的, 属于本条规则的实现, 不能一起禁掉。
    const hits = allSource().filter((f) => /setItem\(\s*['"]vrstaff_theme/.test(f.text))
    expect(hits.map((h) => h.path)).toEqual([])
  })

  it('⭐ UI 组件里不残留裸 hex(图表/图谱走 cssToken 读 token)', () => {
    // 此前只禁了 #3B82F6 与 #6366F1 两个值, 于是 DashboardView 里的
    // #9CBEF0 / #4C82D6 / #8B8B95 全溜过去了 —— "已 token 化"这句话
    // 并没有被真正强制。这条把它变成真的。
    //
    // 合法豁免只有三类, 逐条说明理由(别让它退化成"随手加白名单"):
    //   a) tokens.css            —— token 的定义处, hex 本来就该在这
    //   b) tests/                —— 测试要断言具体色值
    //   c) cssToken(x, '#fallback') 的第二个实参 —— fallback 必须是可读
    //      字面量(token 读不到时用), 它不是"独立的第二份色值定义"
    const HEX = /#[0-9A-Fa-f]{6}\b/g
    const offenders = allSource()
      .filter((f) => !f.path.endsWith('styles/tokens.css') && !f.path.includes('/tests/'))
      .filter((f) => !ALLOWED_HEX_FILES.has(f.path))
      .map((f) => {
        // 剔除 fallback 所在行: 只要一行里出现 cssToken( , 该行的 hex 就是
        // fallback 实参。按行判定而不是跨行正则, 是因为 fallback 常常写成
        // 三元 (`cssToken(t, t === 'x' ? '#111111' : '#222222')`), 跨行正则
        // 会在第一个 hex 处截断, 把第二个漏成"违规"。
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

describe('强调色身份', () => {
  it('tokens.css 用的是新冷蓝 #4C82D6', () => {
    const css = readFileSync(join(SRC, 'styles', 'tokens.css'), 'utf8')
    expect(css).toMatch(/--brand:\s*#4C82D6/i)
  })

  it('main.tsx 的 AntD colorPrimary 与 token 同源(单一真相源)', () => {
    // main.tsx 已不再手抄 hex: colorPrimary 从 tokens.gen.ts 派生。
    // 这条断言锁定"派生关系"本身 —— 有人把 tokens.brand 换回字面量即红。
    const main = readFileSync(join(SRC, 'main.tsx'), 'utf8')
    expect(main).toMatch(/colorPrimary:\s*tokens\.brand\b/)
  })
})

describe('辉光只作状态编码', () => {
  it('辉光 token 只有 live/running/pending/danger 四种, 没有通用装饰性辉光', () => {
    const css = readFileSync(join(SRC, 'styles', 'tokens.css'), 'utf8')
    const glowTokens = [...css.matchAll(/--glow-([a-z-]+):/g)].map((m) => m[1])
    expect([...new Set(glowTokens)].sort()).toEqual(
      ['danger', 'live', 'pending', 'running'].sort()
    )
  })

  it('辉光 token 只被 status-ring-* 类消费, 没有别的引用点', () => {
    const css = stripComments(readFileSync(join(SRC, 'styles', 'tokens.css'), 'utf8'))
    // ⚠️ 按规则块解析, 而不是"从引用点往上一行行找选择器":
    //   `.status-ring-live { box-shadow: var(--glow-live); }` 是**单行规则**,
    //   往上行找会一路走到无关的规则上, 报出一个根本没问题的"泄漏"。
    const ruleRe = /([^{}]+)\{([^{}]*)\}/g
    const offenders: string[] = []
    let m: RegExpExecArray | null
    while ((m = ruleRe.exec(css)) !== null) {
      const [, selector, body] = m
      if (selector.includes('@')) continue // @media / @keyframes
      if (/var\(--glow-/.test(body) && !selector.includes('status-ring-')) {
        offenders.push(selector.trim().replace(/\s+/g, ' '))
      }
    }
    expect(offenders, `这些规则在不该的地方用了辉光: ${offenders.join(' | ')}`).toEqual([])
  })
})

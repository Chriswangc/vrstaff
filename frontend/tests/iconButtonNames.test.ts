/**
 * ============================================================
 * iconButtonNames.test.ts — 图标按钮必须有可访问名
 * ============================================================
 *
 * ⭐ 守的是一条项目硬规矩: **图标按钮必须有可访问名**。
 *
 * 为什么值得单开一个守卫(而不是"下次注意"):
 *   antd 的 `<Button icon={<XOutlined />} />` 只有图标, 没有文字。
 *   而**外层 Tooltip 的 title 不是可访问名** —— 它只在鼠标悬停时
 *   进入 DOM, 读屏器与自动化都拿不到。
 *   结果是一个"无名按钮": 读屏器念"按钮", 浏览器测试定位不到,
 *   用户只能靠猜图标是什么意思。
 *
 *   本项目已经因此翻过车:
 *     · ExtensionManager 的编辑/测试按钮 —— 已补 aria-label;
 *     · 审批中心的**批准/拒绝** —— 那是本页最该被点到的两个按钮,
 *       却一个可访问名都没有, 浏览器测试连它们都点不到;
 *     · 用户/角色/团队管理的行内操作按钮 —— 同款问题。
 *
 * 判定规则(与 HTML 规范一致):
 *   1. 有 aria-label            → 有名字
 *   2. 有 title 属性             → 有名字(title 是可访问名的兜底来源)
 *   3. 有文字子节点              → 有名字
 *   4. 三者都没有               → 违规
 *
 * ⚠️ 扫描是**源码级**的: 真正验证可访问名需要真实渲染, 而这些按钮
 *   分布在数据驱动的表格列里(行数据来自接口), 组件级渲染要把整套
 *   admin API 都替身掉 —— 成本远高于收益。源码级扫描能覆盖"新增按钮
 *   时忘了写名字"这个**主要**引入方式。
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
    } else if (/\.tsx$/.test(name)) {
      out.push(p)
    }
  }
  return out
}

function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

interface ButtonInfo {
  /** 1-based 行号 */
  line: number
  /** 是否带图标(纯图标按钮) */
  hasIcon: boolean
  hasAriaLabel: boolean
  hasTitle: boolean
  /** 文字子节点(去空白/JSX 表达式后) */
  text: string
}

/**
 * 解析一个 JSX 元素标签的结束位置。
 *
 * ⚠️ 必须**括号感知**: `icon={<CheckOutlined />}` 里那个 `>` 在花括号内,
 *   朴素的"找下一个 >"会把它当成标签结束, 于是把标签截断在
 *   `icon={<CheckOutlined /` —— 后面所有属性都看不见, 守卫会误报。
 */
function findTagEnd(src: string, from: number): { end: number; selfClosing: boolean } {
  let depth = 0
  let quote: string | null = null
  for (let i = from; i < src.length; i++) {
    const c = src[i]
    if (quote) {
      if (c === '\\') i++
      else if (c === quote) quote = null
      continue
    }
    if (c === '"' || c === "'" || c === '`') {
      quote = c
      continue
    }
    if (c === '{') depth++
    else if (c === '}') depth--
    else if (c === '>' && depth === 0) {
      const selfClosing = src[i - 1] === '/'
      return { end: i, selfClosing }
    }
  }
  return { end: src.length, selfClosing: false }
}

function scanButtons(src: string): ButtonInfo[] {
  const out: ButtonInfo[] = []
  const re = /<Button(?=[\s/>])/g
  let m: RegExpExecArray | null
  while ((m = re.exec(src)) !== null) {
    const start = m.index
    const { end, selfClosing } = findTagEnd(src, start + '<Button'.length)
    const openTag = src.slice(start, end)
    const children = selfClosing ? '' : src.slice(end + 1, src.indexOf('</Button>', end + 1))
    // 文字子节点: 去掉 JSX 表达式与空白后还剩东西 → 算有名字
    const text = (children || '').replace(/\{[\s\S]*?\}/g, '').trim()
    out.push({
      line: src.slice(0, start).split('\n').length,
      hasIcon: /icon=\{</.test(openTag),
      hasAriaLabel: /aria-label=/.test(openTag),
      hasTitle: /\btitle=/.test(openTag),
      text,
    })
    re.lastIndex = end
  }
  return out
}

const ALL = walk(SRC).map((p) => ({
  path: relative(SRC, p).replace(/\\/g, '/'),
  text: stripComments(readFileSync(p, 'utf8')),
}))

describe('图标按钮的可访问名', () => {
  const violations: string[] = []

  for (const { path, text } of ALL) {
    for (const b of scanButtons(text)) {
      if (!b.hasIcon) continue
      if (b.hasAriaLabel || b.hasTitle || b.text) continue
      violations.push(`${path}:${b.line}  <Button icon={...}/> 没有 aria-label / title / 文字子节点`)
    }
  }

  it('⭐ 没有任何"无名图标按钮"', () => {
    expect(
      violations,
      `以下图标按钮没有可访问名(读屏器只会念"按钮"):\n${violations.join('\n')}`,
    ).toEqual([])
  })

  it('扫描器本身能认出带名字的图标按钮(防守卫空转)', () => {
    // 拿 ExtensionManager 的测试按钮做样本: 它有 aria-label, 不该被报出来
    const ext = ALL.find((f) => f.path.endsWith('ExtensionManager.tsx'))
    expect(ext, 'ExtensionManager.tsx 不见了 —— 扫描器该复核了').toBeTruthy()
    const buttons = scanButtons(ext!.text).filter((b) => b.hasIcon)
    expect(buttons.length, '一个图标按钮都没扫到 —— 扫描器坏了').toBeGreaterThan(0)
    expect(buttons.every((b) => b.hasAriaLabel || b.hasTitle || b.text)).toBe(true)
  })
})

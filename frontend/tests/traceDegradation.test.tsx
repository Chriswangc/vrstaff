/**
 * ============================================================
 * traceDegradation.test.tsx — 降级摘要的可见性守卫
 *   (2026-10-23, 批次 7-M · 补 P7 的最后一环)
 * ============================================================
 *
 * ⭐ 本文件守的是"**降级看得见**"这条链的最后一环:
 *
 *   批次 7-L 把降级写进了 span meta(后端 /api/traces/{run_id} 已经带得出来),
 *   但**前端一个消费者都没有** ⇒ 降级只到 API 层 ⇒
 *   "可计算"不是"看得见"(7-I 的同款教训)。
 *
 *   典型症状: 工具循环降级后, 用户的答案"看起来完全正常",
 *   而这一轮**一个工具都没调** —— 没有这一栏就**没有任何证据**支持"它没调"。
 *
 * 不变量:
 *   1. ⭐ 降级条数用**后端给的** count —— 前端不自己数(第二个真相源)。
 *   2. ⭐ 阶段与原因**只从配对记录读** —— 两个扁平数组**不许**按下标配对
 *      (长度不等时配对 = 张冠李戴)。
 *   3. ⭐ 未知码**原样显示** —— 前端不许猜出一个不存在的降级原因。
 *   4. ⭐ 没有降级 → **不渲染这一栏**(而不是显示"0 次降级"):
 *      "没发生过"与"发生过 0 次"在数据上完全一样, 显示 0 是在替后端编结论。
 *   5. ⭐ 凹陷面不许用 --bg-subtle —— 浅色主题下它是白, 涂在白面板上等于隐形。
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen, waitFor } from '@testing-library/react'

const {
  degradationSummary,
  degradationText,
  degradationStageLabel,
  degradationReasonLabel,
} = await import('../src/degradations')

const TraceRunDrawer = (await import('../src/components/TraceRunDrawer')).default

const DRAWER_SRC = readFileSync(
  join(__dirname, '..', 'src', 'components', 'TraceRunDrawer.tsx'),
  'utf-8',
)
const PREVIEW_SRC = readFileSync(
  join(__dirname, '..', 'src', 'components', 'DocumentPreview.tsx'),
  'utf-8',
)
// ⭐ 2026-10-29 批次 8-E: T18 把 DOM 内联样式搬进 CSS 原子类 ⇒
//   填充现在**住在 CSS 里**, 组件源码里不再有 `background: 'var(--bg-hover)'`。
const WORKFORCE_CSS = readFileSync(
  join(__dirname, '..', 'src', 'styles', 'views', 'workforce.css'),
  'utf-8',
)

/** 造一个 span */
function span(meta: Record<string, any>, name = 'it_support'): any {
  return {
    kind: 'node',
    name,
    duration_ms: 12,
    status: 'ok',
    tokens_in: null,
    tokens_out: null,
    meta,
    created_at: '2026-10-23T00:00:00Z',
  }
}

beforeEach(() => {
  vi.restoreAllMocks()
})

describe('降级摘要 · 读取 (纯函数)', () => {
  it('⭐ 配对记录 → 阶段与原因成对读出', () => {
    const s = degradationSummary({
      degradation_entries: [{ stage: 'tool_loop', reason: 'bind_tools_failed' }],
      degradation_stages: ['tool_loop'],
      degradation_reasons: ['bind_tools_failed'],
      degradation_count: 1,
    })
    expect(s).not.toBeNull()
    expect(s!.count).toBe(1)
    expect(s!.paired).toBe(true)
    expect(degradationText(s!)).toBe('工具循环 · 工具绑定失败')
  })

  it('⭐ 条数用后端给的 count(前端不自己数)', () => {
    const s = degradationSummary({
      degradation_entries: [{ stage: 'tool_loop', reason: 'bind_tools_failed' }],
      degradation_count: 7,
    })
    expect(s!.count).toBe(7)
  })

  it('⭐ 旧行(只有扁平数组)且长度相等 → 可以配对', () => {
    const s = degradationSummary({
      degradation_stages: ['supervisor'],
      degradation_reasons: ['llm_failed'],
      degradation_count: 1,
    })
    expect(s!.paired).toBe(true)
    expect(degradationText(s!)).toBe('派单 · 派单模型调用失败')
  })

  it('⭐⭐ 旧行且长度不等 → **不许配对**(宁可分两栏, 不可张冠李戴)', () => {
    const s = degradationSummary({
      degradation_stages: ['tool_loop'],
      degradation_reasons: ['orphan_reason', 'bind_tools_failed'],
      degradation_count: 2,
    })
    expect(s!.paired).toBe(false)
    expect(s!.entries).toBeNull()
    // 分两栏列: 两边都在, 但没有把 reason 挂到错误的 stage 上
    const text = degradationText(s!)
    expect(text).toContain('工具循环')
    // ⚠️ orphan_reason 是**未知码** ⇒ 原样显示(前端不许猜)
    expect(text).toContain('orphan_reason')
    expect(text).not.toContain('工具循环 · orphan_reason')
  })

  it('⭐ 未知码原样显示(前端不许猜)', () => {
    expect(degradationStageLabel('brand_new_stage')).toBe('brand_new_stage')
    expect(degradationReasonLabel('brand_new_reason')).toBe('brand_new_reason')
  })

  it('⭐ 没有降级 → null(不是"0 次")', () => {
    expect(degradationSummary(undefined)).toBeNull()
    expect(degradationSummary(null)).toBeNull()
    expect(degradationSummary({})).toBeNull()
    expect(degradationSummary({ degradation_count: 0 })).toBeNull()
  })

  it('⭐ 有 count 但读不出记录 → 不显示"0 次降级"', () => {
    const s = degradationSummary({ degradation_count: 3, degradation_entries: [] })
    expect(s).not.toBeNull()
    expect(s!.count).toBe(3)
    expect(s!.paired).toBe(false)
    // 有条数却读不出明细 ⇒ 如实说"明细缺失", 不显示成"0 项"
    expect(degradationText(s!)).toBe('明细缺失')
  })
})

describe('TraceRunDrawer · 降级这一栏真的渲染出来了', () => {
  it('⭐ span 带降级 → 渲染降级栏与原因', async () => {
    const api = await import('../src/api/traces')
    vi.spyOn(api, 'getTraceRun').mockResolvedValue({
      run_id: 'run_1',
      spans: [
        span({
          degradation_entries: [{ stage: 'tool_loop', reason: 'bind_tools_failed' }],
          degradation_stages: ['tool_loop'],
          degradation_reasons: ['bind_tools_failed'],
          degradation_count: 1,
        }),
      ],
    } as any)

    render(<TraceRunDrawer runId="run_1" open onClose={() => {}} />)

    await waitFor(() => {
      expect(screen.getByTestId('trace-degradation')).toBeTruthy()
    })
    const box = screen.getByTestId('trace-degradation')
    expect(box.textContent).toContain('工具循环')
    expect(box.textContent).toContain('工具绑定失败')
  })

  it('⭐ 没有降级 → 不渲染这一栏', async () => {
    const api = await import('../src/api/traces')
    vi.spyOn(api, 'getTraceRun').mockResolvedValue({
      run_id: 'run_2',
      spans: [span({})],
    } as any)

    render(<TraceRunDrawer runId="run_2" open onClose={() => {}} />)

    await waitFor(() => {
      expect(screen.getByText('it_support')).toBeTruthy()
    })
    expect(screen.queryByTestId('trace-degradation')).toBeFalsy()
  })
})

describe('凹陷面不许白卡涂白 (tokens.css 纪律 2)', () => {
  it('⭐ TraceRunDrawer 不得用 --bg-subtle 当填充', () => {
    // ⭐⭐ 2026-10-29 批次 8-E: 这条断言以前是
    //   `expect(DRAWER_SRC).not.toMatch(/background:\s*'var\(--bg-subtle\)'/)`
    //   —— 但 T18 把 DOM 内联样式搬进 CSS 原子类之后, 组件源码里**再也没有**
    //   `background: '...'` 这种写法 ⇒ 那个模式在文件里**根本不存在**
    //   ⇒ 断言恒真 ⇒ 这条守卫变成了**空守卫**(全绿却什么都没守)。
    //   ⇒ 改成**跨两源**核对: 组件用了哪个盒类 ⇒ 那条 CSS 规则不许涂 --bg-subtle。
    const cls = [...DRAWER_SRC.matchAll(/className="([^"]*)"/g)]
      .map((m) => m[1].split(/\s+/).find((c) => c.startsWith('workforce-trace-drawer-block')))
      .filter((c): c is string => !!c)[0]
    expect(cls, 'TraceRunDrawer 里找不到降级栏用的盒类').toBeTruthy()
    const rule = WORKFORCE_CSS.match(new RegExp(`\\.${cls}\\s*\\{[^}]*\\}`))
    expect(rule, `workforce.css 里没有 .${cls} 的规则`).toBeTruthy()
    expect(rule![0]).not.toMatch(/background:\s*var\(--bg-subtle\)/)
  })

  it('⭐ DocumentPreview 不得用 --bg-subtle 当填充(错误框/代码块)', () => {
    // ⭐⭐ 2026-11-20 批次 UX-v6 P2: 错误框与代码块的声明搬进了样式层
    //   (组件里不再有 `background: 'var(--bg-hover)'` 这种写法) ——
    //   原来那条 `expect(PREVIEW_SRC).not.toMatch(/background:\s*'var\(--bg-subtle\)'/)`
    //   于是变成**空守卫**(文件里根本没有这种写法 ⇒ 恒真 ⇒ 什么都没守)。
    //   ⇒ 改成**跨两源**核对 (与上面 TraceRunDrawer 那条同款):
    //     组件用了哪个盒类 ⇒ 那条 CSS 规则不许涂 --bg-subtle。
    const KNOWLEDGE_CSS = readFileSync(
      join(__dirname, '..', 'src', 'styles', 'views', 'knowledge.css'),
      'utf-8',
    )
    const used = [...PREVIEW_SRC.matchAll(/className="([^"]*)"/g)]
      .flatMap((m) => m[1].split(/\s+/))
      .filter((c) => c.startsWith('doc-preview-'))
    expect(used.length, 'DocumentPreview 里找不到它用的预览盒类 ⇒ 判据失明了').toBeGreaterThan(0)
    for (const cls of [...new Set(used)]) {
      const rule = KNOWLEDGE_CSS.match(new RegExp(`\\.${cls}\\s*\\{[^}]*\\}`))
      expect(rule, `knowledge.css 里没有 .${cls} 的规则`).toBeTruthy()
      expect(rule![0], `.${cls} 涂了 --bg-subtle ⇒ 白卡涂白 = 隐形`).not.toMatch(
        /background:\s*var\(--bg-subtle\)/,
      )
    }
    // ⭐ 这两个盒类必须有凹陷面 (bg-hover), 否则"凹陷面"纪律会被悄悄架空
    for (const cls of ['doc-preview-error', 'doc-preview-pre']) {
      const rule = KNOWLEDGE_CSS.match(new RegExp(`\\.${cls}\\s*\\{[^}]*\\}`))
      expect(rule![0], `.${cls} 没有用 --bg-hover 当凹陷面`).toMatch(
        /background:\s*var\(--bg-hover\)/,
      )
    }
  })
})

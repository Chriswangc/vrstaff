/**
 * ============================================================
 * observabilitySnapshot.test.tsx — 观测页的**演示档快照**必须是真的
 * ============================================================
 *
 * ⭐ 守的是 2026-10-31 批次 8-S 坐实的三条活缺陷:
 *   · **G-52** 守卫报表点名了一个**根本不存在的守卫文件**
 *     (`demoBadgeGuard.test.ts` —— 真身是 `.tsx`);
 *   · **G-53** 面板转述的是那个守卫**早已不守**的性质
 *     (「右下角浮动消息面板存在性」vs 现在的「FAB / 通知抽屉 / 点通知不跳页」);
 *   · **G-54** 「用例总数」这个数字**没有任何守卫覆盖**
 *     (注释里那句「有 docs 守卫钉着」是假的 —— 那个守卫不覆盖这一份)。
 *
 * ⚠️ 本文件守的是**效果**: **界面上渲染出来的东西**是不是真的。
 *   源码层 (`backend/tests/test_observability_snapshot_truth.py`) 守的是
 *   "常量里写的" ⇒ 那是两个**独立**的实现, 互不顶替:
 *     · 源码层: 读常量, 与金标集 JSON / 守卫文件的**用例标题**对账;
 *     · 效果层: 渲染面板, 看**屏幕上**的数字与文件名是不是真的。
 *
 * ⭐ 刻意**不重写**源码层那条"描述 ⊆ 某条真实用例标题"的规则 ——
 *   同一规则的 N 个消费点 ⇒ 规则只写一处 (AGENTS.md) ⇒ 两边各写一份,
 *   迟早漂。这里只做源码层做不到的事: **看渲染结果**。
 *
 * ⚠️ 断言纪律:
 *   · **不写死数字**: 「用例总数」的真值从**包**声明的黄金集
 *     (`packs/it_support/eval/golden.yaml`) 现读 (两个独立来源)
 *     ⇒ 金标集变了它自动跟着变, 不会假红。
 *     ⚠️ 前端**没有 yaml 解析器** ⇒ 这里读的是该文件里的 `meta.total` 标量;
 *       那条标量与**实际条数**是否一致由后端守卫
 *       (`tests/docs/test_docs_match_code.py::test_pack_golden_meta_total_matches_actual_count`)
 *       守着 ⇒ 标量撒谎 ⇒ 面板的数字撒谎, 且一定会红。
 *   · **不写死业务文案**: 用 `data-testid` 的**稳定语义键**定位
 *     (`golden-metric-value-total`), 不去匹配中文标签。
 *   · **断言"看不见"而非"不存在"** 同族: 这里断言的是"渲染出来的文件都存在",
 *     不是"某个文件不许出现在源码里" —— 那是另一条规则。
 */

import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

vi.mock('../src/api/traces', () => ({
  getTracesSummary: vi.fn(async () => ({
    runs: 0,
    llm_calls: 0,
    llm_calls_exact: 0,
    llm_calls_estimated: 0,
    avg_node_ms: 0,
    avg_llm_ms: 0,
    tokens_in: 0,
    tokens_out: 0,
    errors: 0,
    citation_compliance_rate: null,
    hallucination_citation_rate: null,
  })),
  getTraceRun: vi.fn(async () => ({ run_id: 'x', spans: [] })),
  getLlmCostBreakdown: vi.fn(async () => ({})),
  // ⭐ 2026-11-23 批次 P2-5: 观测页新增「最近运行」列表 —— 替身必须带上它,
  //   否则组件里的调用变成 undefined, 面板会掉进"取不到"分支。
  getRecentTraces: vi.fn(async () => ({ traces: [], degraded: false })),
}))

const ObservabilityPage = (await import('../src/components/pages/ObservabilityPage')).default

const TESTS_DIR = __dirname
const GOLDEN_YAML = join(
  __dirname,
  '..',
  '..',
  'packs',
  'equipment_ops',
  'eval',
  'golden.yaml',
)

/**
 * 金标集**真值**条数 —— 推导侧来源 (与面板里写的那个数字是两个独立来源)。
 *
 * ⭐ 读 `meta.total` 标量而不是逐条数 cases: 前端没有 yaml 解析器。
 *   该标量与**实际条数**的一致性由后端守卫守着 ⇒ 它撒谎一定会红。
 */
function goldenTruth(): number {
  const text = readFileSync(GOLDEN_YAML, 'utf-8')
  const m = text.match(/^\s*total:\s*(\d+)\s*$/m)
  if (!m) throw new Error(`没读到 ${GOLDEN_YAML} 的 meta.total ⇒ 判据失明`)
  return Number(m[1])
}

/**
 * 面板上渲染出来的**文件名** (`.ts` / `.tsx`)。
 *
 * ⭐⭐ 为什么**不**限定成 `*.test.ts(x)`:
 *   那样写的话, 一个写成 `dagCanvas.spec.tsx` 的行**根本抽不出来**
 *   ⇒ 效果层对它**完全失明** ⇒ 面板上可以挂着一个"不存在的文件名"而无人报错。
 *   ⇒ 这里抽**所有** `.ts`/`.tsx` 名字, 再要求它们都在 `frontend/tests` 下
 *   (面板是**守卫报表** ⇒ 它点名的每个文件都应该是那里的守卫文件)。
 */
function renderedGuardFiles(text: string): string[] {
  return Array.from(new Set(text.match(/[A-Za-z0-9_.-]+\.tsx?/g) ?? []))
}

/** `frontend/tests` 下真实存在的守卫文件名。 */
function realGuardFiles(): Set<string> {
  return new Set(readdirSync(TESTS_DIR).filter((f) => /\.test\.tsx?$/.test(f)))
}

describe('观测页 · 演示档快照必须是真的', () => {
  it('⭐⭐ 黄金评测集面板上的「用例总数」== 金标集真值(现读, 不写死)', () => {
    render(<ObservabilityPage initialTab="golden" />)

    const value = screen.getByTestId('golden-metric-value-total')
    expect((value.textContent || '').trim()).toBe(String(goldenTruth()))
  })

  it('⭐⭐ 守卫报表里渲染出来的每个守卫文件都真实存在', () => {
    render(<ObservabilityPage initialTab="guards" />)

    const panel = screen.getByTestId('guards-panel')
    const files = renderedGuardFiles(panel.textContent || '')
    expect(
      files.length,
      '守卫报表一个守卫文件都没渲染出来 ⇒ 面板是空的(空判据会假绿)',
    ).toBeGreaterThan(0)

    const real = realGuardFiles()
    const missing = files.filter((f) => !real.has(f))
    expect(
      missing,
      '面板点名了不存在的守卫文件 ⇒ 面板展示的是一个不存在的守卫',
    ).toEqual([])
  })

  it('⭐ 反向: 一个不存在的守卫文件必须被抓出来(判据自己有牙齿)', () => {
    const fake = 'PASS  noSuchGuard.test.ts   某条描述'
    const files = renderedGuardFiles(fake)
    expect(files).toContain('noSuchGuard.test.ts')

    const real = realGuardFiles()
    const missing = files.filter((f) => !real.has(f))
    expect(missing).toEqual(['noSuchGuard.test.ts'])
  })
})

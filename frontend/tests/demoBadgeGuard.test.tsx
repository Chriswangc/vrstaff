/**
 * demoBadgeGuard.test.tsx — 「演示档」角标守卫 (2026-10-26 接线深度纪律)
 *
 * ⭐ 守的决策: 真实 API 优先 + 演示档兜底 (Q3 用户确认)。
 *   后端能力不存在的面板 (模型服务商/检索权重/评测集/守卫报表/知识库
 *   权限分组) 是**前端演示态** —— 必须挂 DemoBadge, 否则演示数据会被
 *   当成真实数据 ("演示被当真"比"没有面板"更糟)。
 *
 * 实现: 双层守卫 ——
 *   1. 行为层: DemoBadge 渲染出 data-testid (可被上层断言);
 *   2. 源扫描层: 含演示态面板的四个页面必须 import DemoBadge
 *      (漏挂角标 = 静默欺骗, 页面测试看不出来)。
 */

import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import DemoBadge from '../src/components/DemoBadge'

/**
 * ⭐ 2026-10-29 双模块 IA 重塑: 演示态面板换了位置 ——
 *   · 模型服务商 / 五路权重 / 权限过滤  从 OverviewPage + ChatRetrievalPage
 *     合并进「全局配置」抽屉 (RetrievalConfigDrawer);
 *   · 文件夹权限分组 / 版本 / 索引状态 从 KnowledgeBasePage 搬进 DocumentManager
 *     (文档管理不再是独占页面, 而是右抽屉里的一档);
 *   · 黄金评测集 / 守卫报表 仍在 ObservabilityPage。
 */
const DEMO_PAGES = [
  'components/RetrievalConfigDrawer.tsx', // 模型服务商/五路权重/权限过滤/重排
  'components/DocumentManager.tsx',        // 文件夹权限分组/版本/索引状态
  'components/pages/ObservabilityPage.tsx', // 黄金评测集/守卫报表快照
]

describe('DemoBadge 组件', () => {
  it('渲染出可断言的角标 (data-testid)', () => {
    render(<DemoBadge />)
    expect(screen.getByTestId('demo-badge')).toBeTruthy()
    expect(screen.getByTestId('demo-badge').textContent).toContain('演示档')
  })
})

describe('演示态面板必须挂角标 (源扫描)', () => {
  it.each(DEMO_PAGES)('%s 使用 DemoBadge', (rel) => {
    const src = readFileSync(join(__dirname, '..', 'src', rel), 'utf8')
    expect(src.includes('DemoBadge'), `${rel} 含演示态数据但没有挂 DemoBadge —— 演示会被当真`).toBe(true)
  })

  it('演示页清单本身没有变成空列表 (防手滑清空让守卫假绿)', () => {
    expect(DEMO_PAGES.length).toBe(3)
  })
})

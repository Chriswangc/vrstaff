/**
 * ============================================================
 * migrationGateRetired.test.ts — 切片 4「迁移态不许复活」守卫（前端侧）
 * ============================================================
 *
 * ⭐ 为什么要有这条守卫
 * --------------------
 * 切片 1 的停用闸门（规约决策 71）让被停用的端点回
 * **503 + 迁移标记** `{error:"migrating", slice:N, restore_in:"slice-N"}`，
 * 前端据此进「迁移态」并渲染一块「功能升级中」提示。
 *
 * 名册 / 办公室 / 员工对话在切片 2 恢复、任务 / 审批 / 任务身份对话在
 * 切片 3 恢复 ⇒ 迁移期结束 ⇒ 切片 4 把整套机制**连根拔掉**：
 * 契约模块、错误类、store 状态位、提示组件、样式段全部退场。
 *
 * 删掉机制很容易，**静默复活**才是真风险：
 *   · 前端再加一个 `isMigrationError` 分支 ⇒ 界面多一个**永不出现**的槽位
 *     ⇒ 而槽位里的「取不到」/「退役」/「0」三态语义全乱；
 *   · 更糟的是有人以为「升级中」仍可能出现 ⇒ 又写一套分支 ⇒ 永远走不到。
 *
 * ⇒ 这条守卫守的是「**不许复活**」：前端产品代码里不许再出现任何
 * 迁移态的契约 / 错误类 / 状态位 / 组件 / 样式类名。
 *
 * ⚠️ 判据只扫 **`src/`**（产品代码）：测试与文档可以提到这个词
 *   （那是历史记录与本守卫自己）⇒ 否则这条守卫会要求「把历史也删掉」，
 *   那是另一种病。
 * ============================================================
 */

import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync, statSync, existsSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = join(__dirname, '..', 'src')

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === 'dist' || name === 'coverage') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const SOURCE_FILES = walk(SRC).filter((p) => /\.(ts|tsx|css)$/.test(p))

/** 前端迁移态留下的所有标记（任何一个出现 ⇒ 机制复活了） */
const GATE_MARKERS = [
  'isMigrationError',
  'MigrationError',
  'MigrationInfo',
  'MigrationBody',
  'isMigrationBody',
  'parseMigrationInfo',
  'migrationText',
  'MIGRATION_ERROR',
  'MigrationNotice',
  'migration-notice',
]

describe('切片 4 · 迁移态机制不许复活', () => {
  it('迁移态契约模块已删除', () => {
    expect(existsSync(join(SRC, 'api', 'migration.ts'))).toBe(false)
  })

  it('迁移态提示组件已删除', () => {
    expect(existsSync(join(SRC, 'components', 'MigrationNotice.tsx'))).toBe(false)
  })

  it('产品代码里没有任何迁移态标记', () => {
    const offenders: string[] = []
    for (const f of SOURCE_FILES) {
      const text = readFileSync(f, 'utf-8')
      for (const marker of GATE_MARKERS) {
        if (text.includes(marker)) offenders.push(`${relative(SRC, f)}: ${marker}`)
      }
    }
    expect(offenders, `迁移态标记复活了:\n  ${offenders.join('\n  ')}`).toEqual([])
  })

  it('store 里不再有 migration 状态位', () => {
    const offenders: string[] = []
    for (const f of SOURCE_FILES.filter((p) => p.includes(`${'stores'}`))) {
      const text = readFileSync(f, 'utf-8')
      if (/^\s*migration\s*:/m.test(text)) offenders.push(relative(SRC, f))
    }
    expect(offenders, `store 里还有 migration 状态位:\n  ${offenders.join('\n  ')}`).toEqual([])
  })

  it('样式层不再有迁移态类名', () => {
    const offenders: string[] = []
    for (const f of SOURCE_FILES.filter((p) => p.endsWith('.css'))) {
      const text = readFileSync(f, 'utf-8')
      if (text.includes('migration-notice')) offenders.push(relative(SRC, f))
    }
    expect(offenders, `样式层还有迁移态类名:\n  ${offenders.join('\n  ')}`).toEqual([])
  })
})

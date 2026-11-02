/**
 * =================================================================
 * tests/countBadge.test.tsx — 计数徽标「不许封顶」守卫 (2026-10-30 批次 8-L)
 * =================================================================
 *
 * ⭐⭐ 这条守卫守的是一个**只在渲染层发生的封顶**:
 *
 *   8-L 把「徽标封顶在 50」的病根修掉了 —— 后端补了 total, 前端也读了 total。
 *   但 antd 的 `Badge` 默认 `overflowCount=99` ⇒ 137 条待审批被渲染成 **"99+"**。
 *
 *   ⭐ 换了个数字封顶, **不算修好**:
 *     · "50"  在撒谎(它看起来像个精确值, 实际是页大小);
 *     · "99+" 至少诚实地说"至少 99" —— 但它让界面**无法区分 99 和 137**,
 *       而后端刚刚才把精确总数送到前端, 渲染层又丢掉 = 白送。
 *     · 更糟的是**同屏两个数字**: 通知抽屉写「待我审批 (137)」,
 *       右下角角标写「99+」—— 同一个集合、同一时刻, 读者没法判断哪个是真的。
 *
 *   ⇒ 计数徽标必须**照实显示**: 一个数在同一个数上只允许一种写法。
 *
 * ⭐⭐ 本守卫分两层:
 *   ① 行为层: CountBadge 渲染出的数字必须**精确等于**传入的 count。
 *   ② 结构层: src 下**只有 CountBadge.tsx 允许**从 antd 导入 Badge ——
 *      否则有人新加一个 `<Badge count={n} />` 就绕过了封顶规则,
 *      而所有单测都还是绿的 (因为它们测的是 CountBadge, 不是绕过它的新代码)。
 *      (这正是"守卫钉的是机制不是效果"的反面: 必须把**绕过路径**也堵上。)
 */

import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import CountBadge, { COUNT_OVERFLOW_THRESHOLD } from '../src/components/CountBadge'
import { badgeText } from './helpers/countBadge'

const SRC = join(__dirname, '..', 'src')
const COUNT_BADGE_FILE = join(SRC, 'components', 'CountBadge.tsx')

/** 递归收集 src 下的所有源码文件 (含 .ts/.tsx)。 */
function sourceFiles(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      out.push(...sourceFiles(full))
    } else if (/\.(ts|tsx)$/.test(entry)) {
      out.push(full)
    }
  }
  return out
}

/** 从 'antd' 的 import 语句里取出所有具名 specifier (去掉 type 前缀)。 */
function antdNamedImports(code: string): string[] {
  const out: string[] = []
  const re = /import\s*\{([^}]*)\}\s*from\s*'antd'/g
  let m: RegExpExecArray | null
  while ((m = re.exec(code)) !== null) {
    for (const raw of m[1].split(',')) {
      const spec = raw.trim().replace(/^type\s+/, '')
      if (spec) out.push(spec)
    }
  }
  return out
}

describe('CountBadge —— 计数徽标不许封顶', () => {
  it('⭐⭐ 三位数必须**精确显示**, 不得变成 99+', () => {
    const { container } = render(
      <CountBadge count={137}>
        <span>dot</span>
      </CountBadge>,
    )
    const text = badgeText(container)
    expect(text).toBe('137')
    expect(text).not.toContain('99+')
  })

  it('⭐ 四位数同样不许封顶', () => {
    const { container } = render(
      <CountBadge count={1500}>
        <span>dot</span>
      </CountBadge>,
    )
    expect(badgeText(container)).toBe('1500')
  })

  it('⭐ 溢出阈值必须远高于任何真实业务量 (否则等于又设了一个封顶)', () => {
    expect(COUNT_OVERFLOW_THRESHOLD).toBeGreaterThanOrEqual(10000)
  })

  it('⭐⭐ 结构层: src 下只有 CountBadge.tsx 允许从 antd 导入 Badge', () => {
    const offenders: string[] = []
    for (const file of sourceFiles(SRC)) {
      if (file === COUNT_BADGE_FILE) continue
      const code = readFileSync(file, 'utf-8')
      const specs = antdNamedImports(code)
      // 只认"裸 Badge" —— `BadgeIcon` 是本项目自己的组件, 不是 antd 的
      const usesBadge = specs.some((s) => s === 'Badge' || s.startsWith('Badge as'))
      if (usesBadge) offenders.push(file.replace(SRC, 'src'))
    }
    expect(offenders).toEqual([])
  })

  it('⭐⭐ 结构层: 直接写 <Badge count= 也一律禁止 (绕过 wrapper 的写法)', () => {
    const offenders: string[] = []
    for (const file of sourceFiles(SRC)) {
      if (file === COUNT_BADGE_FILE) continue
      const code = readFileSync(file, 'utf-8')
      // ⚠️ `<Badge` 后面不能紧跟标识符字符 (否则会误伤 <BadgeIcon)
      if (/<Badge\b[^>]*\bcount\s*=/.test(code)) {
        offenders.push(file.replace(SRC, 'src'))
      }
    }
    expect(offenders).toEqual([])
  })
})

/**
 * appHooksOrder.test.ts — App 的 hook 顺序不变量
 *
 * 登录前后若注册的 hook 数量不同，React 会以 “Rendered more hooks” 崩掉整页。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const SRC = resolve(__dirname, '../src/App.tsx')
const lines = readFileSync(SRC, 'utf-8').split('\n')

function firstEarlyReturn(): number | null {
  const i = lines.findIndex((line) => /^\s+return\s+(<|null)/.test(line))
  return i === -1 ? null : i + 1
}

function hookLines(): number[] {
  const out: number[] = []
  lines.forEach((line, index) => {
    const code = line.replace(/\/\/.*$/, '').trim()
    if (/^const\s+(\{[^}]*\}|\[[^\]]*\]|[A-Za-z_$][\w$]*)\s*=\s*use[A-Z]\w*\s*\(/.test(code)) {
      out.push(index + 1)
    }
  })
  return out
}

describe('App.tsx hooks 顺序', () => {
  it('存在登录页守卫', () => {
    expect(firstEarlyReturn()).not.toBeNull()
    expect(lines.join('\n')).toContain('LoginPage')
  })

  it('任何 use*() 都不在早返回之后', () => {
    const guard = firstEarlyReturn()!
    expect(hookLines().filter((line) => line > guard)).toEqual([])
  })

  it('路由与登录态 hook 都在守卫之前注册', () => {
    const guard = firstEarlyReturn()!
    for (const name of ['useLocation(', 'useAuthStore(']) {
      const index = lines.findIndex((line) => line.includes(name))
      expect(index, `${name} 应在 App.tsx 中被调用`).toBeGreaterThan(-1)
      expect(index + 1, `${name} 必须在登录早返回之前`).toBeLessThan(guard)
    }
  })

  it('AppLayout 无早返回，导航与抽屉 hook 顺序稳定', () => {
    const layout = readFileSync(resolve(__dirname, '../src/layouts/AppLayout.tsx'), 'utf-8')
    expect(layout).toContain('useLocation()')
    expect(layout).toContain('useNavigate()')
    expect(layout).toContain('useDrawerStore(')
    expect(layout).not.toMatch(/^\s+return\s+(<|null)/m)
  })
})

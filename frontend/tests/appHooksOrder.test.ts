/**
 * App.tsx 的 hooks 顺序不变量
 *
 * ⭐ 这条测试守的是一个**整页白屏**级别的崩溃:
 *
 *   `const chatStore = useChatStore()` 曾被写在
 *   `if (!user || mustChangePassword) return <LoginPage />` 的**后面**。
 *   于是未登录那次 render 不注册这个 hook、登录后才注册, React 直接抛:
 *     "Rendered more hooks than during the previous render"
 *   整个应用崩掉, 而报错文案完全看不出跟 store 或登录流程有关,
 *   排障方向会被带偏很久。
 *
 * 纯静态检查: hooks 必须在所有早返回之前注册。这条规则靠 code review
 * 极易漏 —— 新加一个 hook 顺手写在已有的早返回下面, tsc 和 lint 都不会报,
 * 只有运行时才炸。所以必须由测试钉住。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const SRC = resolve(__dirname, '../src/App.tsx')
const lines = readFileSync(SRC, 'utf-8').split('\n')

/** 组件体里第一个早返回(`return <X />` 或 `return null`)的行号, 1-based */
function firstEarlyReturn(): number | null {
  const i = lines.findIndex((l) => /^\s+return\s+(<|null)/.test(l))
  return i === -1 ? null : i + 1
}

/** 顶层 hook 调用(`const x = useX()` / `const [a,b] = useState()`)的行号 */
function hookLines(): number[] {
  const out: number[] = []
  lines.forEach((l, i) => {
    const s = l.replace(/\/\/.*$/, '').trim()
    if (/^const\s+(\{[^}]*\}|\[[^\]]*\]|[A-Za-z_$][\w$]*)\s*=\s*use[A-Z]\w*\s*\(/.test(s)) {
      out.push(i + 1)
    }
  })
  return out
}

describe('App.tsx hooks 顺序', () => {
  it('存在登录页守卫(前置: 确认本测试针对的代码路径存在)', () => {
    expect(firstEarlyReturn()).not.toBeNull()
    expect(lines.join('\n')).toContain('LoginPage')
  })

  it('任何 use*() 都不在早返回之后', () => {
    const guard = firstEarlyReturn()!
    const offenders = hookLines().filter((n) => n > guard)
    expect(
      offenders,
      'hook 写在早返回之后 → 登录前后注册的 hook 数量不一致 → "Rendered more hooks" 白屏',
    ).toEqual([])
  })

  it('每个被调用的 store hook 都在 LoginPage 守卫之前注册', () => {
    // 2026-10-26 三栏新架构: App 不再直接订阅 chat store (对话相关的订阅
    // 移入 ChatWindow / ChatRetrievalPage)。
    // ⭐ 2026-12-16 S5: 双模块切换器退役后 App 也不再订阅 conversation /
    //   workforce store; App 自己的 store hooks 是 auth / navigation / drawer
    //   —— 它们仍然全部必须注册在早返回之前 (同一条白屏不变量)。
    const guard = firstEarlyReturn()!
    const hookNames = ['useAuthStore(', 'useNavigationStore(', 'useDrawerStore(']
    for (const name of hookNames) {
      const i = lines.findIndex((l) => l.includes(name))
      expect(i, `${name} 应在 App.tsx 中被调用`).toBeGreaterThan(-1)
      expect(
        i + 1,
        `${name} 必须注册在 \`return <LoginPage />\` 之前, 否则登录瞬间崩溃`,
      ).toBeLessThan(guard)
    }
  })

  it('useNavigationStore 确实被 App.tsx 引用(防止守卫形同虚设)', () => {
    // 若有人把 navStore 改成局部 import, 上面的行号断言会指向错误的行
    expect(lines.join('\n')).toMatch(/import\s*\{\s*useNavigationStore\s*\}\s*from/)
  })
})

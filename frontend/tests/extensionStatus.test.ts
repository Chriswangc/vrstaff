/**
 * ============================================================
 * 拓展页「状态」列: 没测过活就不许说它好 (2026-10-20)
 * ============================================================
 *
 * 事故形态(浏览器级实测):
 *   拓展页每一行都显示「运行中」——包括:
 *     - WeKnora (内置): 部署里 WEKNORA_ENABLED=false, 服务根本没开
 *     - 内置 demo MCP server: 只有 submit_reimbursement 这类业务工具,
 *       连"能不能通"都没验证过
 *   根因: 后端把 extensions.status 在**启动期写死**成 'active', 之后只在
 *   改 enabled 时跟着动一下; 前端又是 `status === 'active' ? 运行中 : 错误`。
 *   两边合谋, 界面对着用户说"它在跑", 而真相是"没人知道它在不在跑"。
 *
 * ⭐ 切片 2 · 2d 之后的词汇表**只有四档**（决策 49 / 65 / 80）:
 *   active / unavailable / error / unknown
 *   ⇒ 不再有 'inactive'（用户停用）：写接口下线后**没有启停开关**能产生它
 *     ⇒ 渲染它 = 渲染一个没人能产生的状态（用户会以为那个能力被人关了）。
 *
 * 这条用例守的是**词汇表**: 四档状态各一条, 尤其钉死
 *   'unknown'(没探过) → 「未检测」, **绝不能**是「运行中」。
 * 只测纯函数(不渲染 antd 表格) —— 要守的是一条判定, 不是一棵组件树。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { presentExtensionStatus, presentExtensionRisk } from '../src/components/extensionStatus'
import { EXTENSION_STATUS, type ExtensionItem } from '../src/api/extensions'

function ext(over: Partial<ExtensionItem> = {}): ExtensionItem {
  return {
    id: 'it_forensics',
    name: 'IT 取证工具',
    description: '',
    type: 'mcp',
    builtin: false,
    risk: 'READ',
    bound_roles: ['it_support'],
    config: {},
    status: 'unknown',
    ...over,
  }
}

describe('拓展页状态列', () => {
  it('探活通过 → 「运行中」', () => {
    const p = presentExtensionStatus(ext({ status: 'active', status_detail: 'MCP 可达' }))
    expect(p.label).toBe('运行中')
    expect(p.isError).toBe(false)
  })

  it('探活失败 → 「错误」且被标为坏状态', () => {
    const p = presentExtensionStatus(ext({ status: 'error', status_detail: 'MCP 不可达' }))
    expect(p.label).toBe('错误')
    expect(p.isError).toBe(true)
    expect(p.hint).toContain('MCP 不可达')
  })

  it('包里声明不成立 → 「不可用」(不是「错误」, 也不是「运行中」)', () => {
    const p = presentExtensionStatus(
      ext({ status: 'unavailable', status_detail: '内置 server 脚本不存在' }),
    )
    expect(p.label).toBe('不可用')
    expect(p.isError).toBe(false)
  })

  it('⭐ 从没探过活 → 「未检测」, 绝不能是「运行中」', () => {
    const p = presentExtensionStatus(ext({ status: 'unknown' }))
    expect(p.label).toBe('未检测')
    expect(p.label).not.toBe('运行中')
    expect(p.isError).toBe(false)
  })

  it('⭐ 后端将来加一档未知状态时, 保守显示「未检测」而不是「运行中」', () => {
    // 这是**故意**的保守默认: 未知状态最坏是"我不知道",
    // 而不是"它好着呢"(说谎)。这条断言守住这个方向。
    const p = presentExtensionStatus(ext({ status: 'brand_new_status_from_backend' }))
    expect(p.label).toBe('未检测')
    expect(p.label).not.toBe('运行中')
  })

  it('「未检测」要告诉用户下一步做什么', () => {
    const p = presentExtensionStatus(ext({ status: 'unknown' }))
    expect(p.hint).toContain('检测')
  })

  it('⭐ 词汇表里**没有** inactive（写接口下线 ⇒ 没有启停开关）', () => {
    expect(Object.values(EXTENSION_STATUS)).not.toContain('inactive')
    // 一档"用户停用"没有产生源 ⇒ 渲染它只会骗用户
    const p = presentExtensionStatus(ext({ status: 'inactive' as any }))
    expect(p.label).toBe('未检测')
  })
})

describe('风险档列', () => {
  it('四档风险各有说法', () => {
    expect(presentExtensionRisk('READ').label).toBe('READ')
    expect(presentExtensionRisk('WRITE').label).toBe('WRITE')
    expect(presentExtensionRisk('EXTERNAL').label).toBe('EXTERNAL')
    expect(presentExtensionRisk('DESTRUCTIVE').label).toBe('DESTRUCTIVE')
  })

  it('⭐ 破坏性档必须说清「每条都要审批」', () => {
    expect(presentExtensionRisk('DESTRUCTIVE').hint).toContain('审批')
  })

  it('未知风险档不许被渲染成某个已知档', () => {
    expect(presentExtensionRisk('WEIRD').label).toBe('WEIRD')
  })
})

/**
 * ⭐ 前后端的状态词汇表必须**逐字一致**。
 *
 * 为什么要跨语言守: 后端在 Python 里定义 STATUS_* , 前端在 TS 里定义
 * EXTENSION_STATUS —— 两份真相源, 中间隔着一道"人工同步"。
 * 后端加一档而前端没加, 前端就会把它落到 default 分支(显示「未检测」),
 * 于是新状态**静默降级**而不是报错; 反过来前端加了后端没有的, 则是永远
 * 走不到的死档。两种漂移都不会让任何测试变红, 直到有人发现界面上少了一档。
 *
 * 做法: 直接读后端源码里 STATUS_* 的字面量, 与前端表逐项比对。
 * (与 tokensGenSync.test.ts 同一思路: 生成的产物必须与源头一致。)
 */
describe('前后端状态词汇表一致', () => {
  it('前端 EXTENSION_STATUS 的每一档都存在于后端 STATUS_*', () => {
    const backendSrc = readFileSync(
      resolve(__dirname, '../../backend/app/modules/extensions/router.py'),
      'utf-8',
    )
    const backendValues = new Set(
      [...backendSrc.matchAll(/^STATUS_[A-Z_]+\s*=\s*"([a-z_]+)"/gm)].map((m) => m[1]),
    )
    expect(backendValues.size, '没从后端源码里解析出 STATUS_* —— 匹配式可能过期了')
      .toBeGreaterThan(0)

    const frontendValues = Object.values(EXTENSION_STATUS)
    for (const v of frontendValues) {
      expect(
        backendValues.has(v),
        `前端有 "${v}" 而后端没有 —— 两份词汇表漂移了, 界面会把它落到 default 分支`,
      ).toBe(true)
    }
  })

  it('后端每一档 STATUS_* 都在前端有对应', () => {
    const backendSrc = readFileSync(
      resolve(__dirname, '../../backend/app/modules/extensions/router.py'),
      'utf-8',
    )
    const backendValues = [
      ...backendSrc.matchAll(/^STATUS_[A-Z_]+\s*=\s*"([a-z_]+)"/gm),
    ].map((m) => m[1])
    const frontendValues = Object.values(EXTENSION_STATUS)
    for (const v of backendValues) {
      expect(
        frontendValues.includes(v as any),
        `后端新增了 "${v}" 而前端没有 —— 前端会把它显示成「未检测」`,
      ).toBe(true)
    }
  })
})

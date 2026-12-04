/**
 * profileStore.test.ts — 空态领域文案 store
 *
 * 锁定的契约:
 *   1. 成功后 welcome / suggestions / loaded 全部就位
 *   2. ⭐ 失败后 loaded 仍为 false、suggestions 为空数组、**且不抛**
 *      —— 这是 D6 的核心: 前端绝不回退本地兜底文案。
 *      一旦有人在这里塞一个 DEFAULT_WELCOME, 换域后界面就会继续用旧领域
 *      的措辞, 而接口一切正常、没有任何报错。
 *   3. 失败不是"错误状态": UI 对未加载与加载失败是同一种表现(什么都不渲染),
 *      所以 store 也不该区分二者。
 */

import { describe, it, expect, beforeEach, vi } from 'vitest'

import { useProfileStore } from '../src/stores/profile'
import * as profileApi from '../src/api/profile'

const VIEW = {
  welcome: { title: 'VRstaff 企业知识助手', description: '知识查询 · 业务流程 · 故障排查 · 工单服务' },
  suggestions: [
    { key: 'knowledge', intent: 'knowledge', label: '支付网关有哪些核心功能？' },
    { key: 'business', intent: 'business', label: '订单支付流程是怎样的？' },
    { key: 'troubleshoot', intent: 'troubleshoot', label: '支付网关报 ERR-SYS5001 怎么处理？' },
    { key: 'claim', intent: 'claim', label: '怎么提交工单？' },
  ],
}

beforeEach(() => {
  useProfileStore.setState({ welcome: null, suggestions: [], loaded: false })
  vi.restoreAllMocks()
})

describe('profile store · 加载成功', () => {
  it('写入 welcome / suggestions / loaded', async () => {
    vi.spyOn(profileApi, 'fetchProfile').mockResolvedValue(VIEW)

    await useProfileStore.getState().fetchProfile()

    const s = useProfileStore.getState()
    expect(s.loaded).toBe(true)
    expect(s.welcome).toEqual(VIEW.welcome)
    expect(s.suggestions).toHaveLength(4)
  })

  it('后端返回空数组时 suggestions 为空, 不崩', async () => {
    vi.spyOn(profileApi, 'fetchProfile').mockResolvedValue({
      ...VIEW,
      suggestions: [],
    })

    await useProfileStore.getState().fetchProfile()

    expect(useProfileStore.getState().suggestions).toEqual([])
    expect(useProfileStore.getState().loaded).toBe(true)
  })

  it('后端缺 suggestions 字段时归一成空数组', async () => {
    // 契约: 前端只管渲染拿到的数组, 长度不自己在本地推算
    vi.spyOn(profileApi, 'fetchProfile').mockResolvedValue({
      welcome: VIEW.welcome,
    } as unknown as typeof VIEW)

    await useProfileStore.getState().fetchProfile()

    expect(useProfileStore.getState().suggestions).toEqual([])
  })
})

describe('profile store · 加载失败（D6：不回退本地文案）', () => {
  it('不抛异常, loaded 保持 false', async () => {
    vi.spyOn(profileApi, 'fetchProfile').mockRejectedValue(new Error('network down'))

    await expect(useProfileStore.getState().fetchProfile()).resolves.toBeUndefined()

    const s = useProfileStore.getState()
    expect(s.loaded).toBe(false)
    expect(s.welcome).toBeNull()
    expect(s.suggestions).toEqual([])
  })

  it('⭐ 失败后不得出现任何兜底文案', () => {
    // 这是本次改造最容易被"顺手加回来"的地方。
    // 源码级断言: store 里不得出现 DEFAULT_/FALLBACK_ 之类的本地常量。
    const { readFileSync } = require('node:fs') as typeof import('node:fs')
    const src = readFileSync('src/stores/profile.ts', 'utf-8')
    expect(src).not.toMatch(/DEFAULT_|FALLBACK_/)
    expect(src).not.toMatch(/知识助手|故障排查|工单/)
  })
})

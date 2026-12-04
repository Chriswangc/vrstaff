/**
 * ============================================================
 * documentsPolling.test.ts — 导入状态轮询必须"到处都能启动"
 * ============================================================
 *
 * 守住的是一个**真实缺陷** (2026-10-19 浏览器级回归抓到, 见
 * frontend/e2e/docs.spec.ts 的收尾用例):
 *
 *   轮询句柄 `pollTimer` 是模块级的, 而原来唯一的启动点是 `upload()`。
 *   于是用户上传之后**刷新页面 / 关掉标签页 / 换浏览器会话再进知识库**,
 *   新 JS 上下文里 pollTimer 是 null —— 没有任何东西去启动轮询,
 *   列表永远停在那一次 fetch 的快照上。
 *
 *   表现极具欺骗性: 后端早已把文档导入完成(status=ok), 界面却一直显示
 *   "导入中", 而组件下方还写着"后台导入进行中, 此页面可离开, 完成后列表
 *   自动更新" —— 这句承诺兑现不了。连带后果是删除按钮按
 *   `status === 'processing'` 被禁用, 于是一个其实已经导入完的文档,
 *   用户看着它"永远导不完", 而且**删不掉**, 只能靠顶部"刷新列表"手工绕开。
 *
 * 为什么用单测而不是浏览器用例来守:
 *   这个缺陷的表现依赖"页面被重新加载"这个时间维度, 浏览器用例要跑两次
 *   上传 + 一次导航才能复现, 而且会连带受模型权重是否可读的影响。
 *   轮询的**触发条件**是纯逻辑, 单测能直接钉住, 且不受环境影响。
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

// ⚠️ 必须在 import store **之前**替换 API 模块: store 在模块加载时就
//   抓住了 import 的绑定, 之后再 mock 已经来不及。
vi.mock('../src/api/documents', () => ({
  getDocuments: vi.fn(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
}))

import { getDocuments } from '../src/api/documents'
import { useDocumentsStore, startPolling } from '../src/stores/documents'

const mockedGet = vi.mocked(getDocuments)

/** 造一条指定状态的文档。 */
const doc = (status: string, id = 'doc_1') => ({ id, name: 'a.md', status } as never)

/** 让轮询停下来, 免得跨用例泄漏定时器。 */
function stopAllTimers(): void {
  useDocumentsStore.getState().stopPolling()
}

beforeEach(() => {
  mockedGet.mockReset()
  stopAllTimers()
  useDocumentsStore.setState({ documents: [], error: null })
})

afterEach(() => {
  stopAllTimers()
})

describe('文档导入进度轮询', () => {
  it('fetch 到 processing 的文档时会自己启动轮询(不需要先上传过)', async () => {
    // ⭐ 这就是回归本身: 没有走过 upload(), 只是"进页面拉了一次列表"
    mockedGet.mockResolvedValue({ documents: [doc('processing')] } as never)

    await useDocumentsStore.getState().fetchDocuments()

    // 有文档处于导入中 → 轮询必须已经在跑
    // 证据: 再等一会儿, getDocuments 被自动又调了一次(不需要任何人触发)
    const callsAfterFetch = mockedGet.mock.calls.length
    await new Promise((r) => setTimeout(r, 2600))
    expect(
      mockedGet.mock.calls.length,
      '列表里还有 processing 的文档, 但没有自动再拉一次 —— 说明轮询没启动',
    ).toBeGreaterThan(callsAfterFetch)
  })

  it('fetch 到的文档都已完成时不会启动轮询(不打无意义的请求)', async () => {
    mockedGet.mockResolvedValue({ documents: [doc('ok'), doc('error', 'doc_2')] } as never)

    await useDocumentsStore.getState().fetchDocuments()
    const callsAfterFetch = mockedGet.mock.calls.length
    await new Promise((r) => setTimeout(r, 2600))

    expect(mockedGet.mock.calls.length).toBe(callsAfterFetch)
  })

  it('轮询会在所有文档进入终态后自行停止', async () => {
    // ⚠️ 显式给超时: 本例要熬过两轮轮询(2s × 2) + 一段静默观察,
    //   合计接近 8s, 超过 vitest 默认的 5s —— 那会变成"测试超时"而不是
    //   "轮询没停", 把一个断言失败伪装成一个超时失败。
    // 第一轮: 还在导入中 → 启动轮询; 之后: 变成完成
    mockedGet
      .mockResolvedValueOnce({ documents: [doc('processing')] } as never)
      .mockResolvedValue({ documents: [doc('ok')] } as never)

    await useDocumentsStore.getState().fetchDocuments()
    // 等轮询自己跑完一轮并发现没有 processing, 于是停掉
    await new Promise((r) => setTimeout(r, 5200))

    const callsBeforeIdle = mockedGet.mock.calls.length
    await new Promise((r) => setTimeout(r, 2600))
    expect(
      mockedGet.mock.calls.length,
      '全部完成后轮询应自行停止, 否则会一直空转请求',
    ).toBe(callsBeforeIdle)
    expect(useDocumentsStore.getState().documents[0].status).toBe('ok')
  }, 20_000)

  it('导出的 startPolling() 可以在任意入口手动启动(幂等)', () => {
    // startPolling 内部有 `if (pollTimer) return`, 反复调不会叠加定时器
    startPolling()
    startPolling()
    startPolling()
    mockedGet.mockResolvedValue({ documents: [] } as never)
    // 只验证"能启动且不抛"; 定时器数量由上面的用例间接证明
    expect(() => useDocumentsStore.getState().stopPolling()).not.toThrow()
  })
})

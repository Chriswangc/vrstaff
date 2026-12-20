/**
 * ============================================================
 * useTableQuery.test.tsx — 列表取数 hook (页面模板 · DocCRM 对齐, M04)
 * ============================================================
 *
 * ⭐ 守的是四条性质 (规约 §八 M04「hook useTableQuery (分页、查询参数、
 *   AbortController、竞态序号)」):
 *   ① 参数: 挂载即取第 1 页; 翻页不回首页; 换每页条数 / 提交新检索词 / 换筛选 ⇒ 回第 1 页;
 *   ② 竞态: 迟到的旧响应被丢弃, 只认最新一次;
 *   ③ 中断: 新请求中断上一次, 卸载时中断在途请求;
 *   ④ 诚实: 取数失败 ⇒ error 如实上报, 不清空旧数据, 也不把它演成空表。
 */

import { describe, it, expect, vi } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import { DEFAULT_PAGE_SIZE, useTableQuery } from '../src/hooks/useTableQuery'

interface Row {
  id: string
}

interface Query {
  page: number
  pageSize: number
  search: string
  status?: string
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

type Call = { query: Query; signal: AbortSignal; d: ReturnType<typeof deferred<{ items: Row[]; total: number }>> }

/** 每次 fetcher 调用都记下来, 并给一个由测试手动结算的 Promise。 */
function scriptedFetcher() {
  const calls: Call[] = []
  const fetcher = vi.fn((query: Query, signal: AbortSignal) => {
    const d = deferred<{ items: Row[]; total: number }>()
    calls.push({ query, signal, d })
    return d.promise
  })
  return { calls, fetcher }
}

const ok = (id: string, total = 1) => ({ items: [{ id }], total })

describe('useTableQuery · 参数', () => {
  it('挂载即取数: 第 1 页 / 默认每页 20 / 空检索; 成功后回填 items / total / params', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))

    expect(calls).toHaveLength(1)
    expect(calls[0].query).toEqual({ page: 1, pageSize: DEFAULT_PAGE_SIZE, search: '' })
    expect(result.current.loading).toBe(true)
    expect(result.current.total).toBeNull()

    await act(async () => {
      calls[0].d.resolve(ok('a', 37))
    })

    expect(result.current.loading).toBe(false)
    expect(result.current.items).toEqual([{ id: 'a' }])
    expect(result.current.total).toBe(37)
    expect(result.current.params).toEqual(calls[0].query)
    expect(result.current.error).toBeNull()
  })

  it('翻页: 用新页码重取, 不回第 1 页', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    await act(async () => calls[0].d.resolve(ok('a')))

    act(() => result.current.setPage(3))

    expect(calls).toHaveLength(2)
    expect(calls[1].query.page).toBe(3)
  })

  it('换每页条数 / 提交新检索词 ⇒ 回到第 1 页', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    await act(async () => calls[0].d.resolve(ok('a')))
    act(() => result.current.setPage(2))
    await act(async () => calls[1].d.resolve(ok('a')))

    act(() => result.current.setPageSize(50))
    expect(calls[2].query).toMatchObject({ page: 1, pageSize: 50 })

    act(() => result.current.setSearch('  华东  '.trim()))
    expect(calls[3].query).toMatchObject({ page: 1, search: '华东' })
  })

  it('提交与当前相同的检索词 ⇒ 不重取 (回车空敲不算一次检索)', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    await act(async () => calls[0].d.resolve(ok('a')))

    act(() => result.current.setSearch('华东'))
    await act(async () => calls[1].d.resolve(ok('a')))
    act(() => result.current.setSearch('华东'))

    expect(calls).toHaveLength(2)
  })

  it('筛选条件变化 ⇒ 回到第 1 页重取, 条件随参数下发', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const base = { status: 'active' }
    const { result, rerender } = renderHook(
      ({ filters }: { filters: { status: string } }) => useTableQuery<Query, Row>({ fetcher, filters }),
      { initialProps: { filters: base } },
    )
    await act(async () => calls[0].d.resolve(ok('a')))
    act(() => result.current.setPage(2))
    await act(async () => calls[1].d.resolve(ok('a')))

    rerender({ filters: { status: 'lost' } })

    expect(calls[2].query).toMatchObject({ page: 1, status: 'lost' })
  })
})

describe('useTableQuery · 竞态与中断', () => {
  it('⭐ 旧请求迟到 ⇒ 丢弃, 只认最新一次响应', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    act(() => result.current.setPage(2))

    // 第 2 页先回, 第 1 页后回
    await act(async () => calls[1].d.resolve(ok('page-2')))
    await act(async () => calls[0].d.resolve(ok('page-1')))

    expect(result.current.items).toEqual([{ id: 'page-2' }])
    expect(result.current.params?.page).toBe(2)
    expect(result.current.loading).toBe(false)
  })

  it('旧请求迟到的失败 ⇒ 丢弃 (不让它把好的结果染成错误态)', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    act(() => result.current.setPage(2))
    await act(async () => calls[1].d.resolve(ok('page-2')))

    await act(async () => calls[0].d.reject(new Error('迟到的失败')))

    expect(result.current.error).toBeNull()
    expect(result.current.items).toEqual([{ id: 'page-2' }])
  })

  it('新请求中断上一次; 卸载时中断在途请求', () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result, unmount } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    act(() => result.current.setPage(2))
    expect(calls[0].signal.aborted).toBe(true)
    expect(calls[1].signal.aborted).toBe(false)

    unmount()
    expect(calls[1].signal.aborted).toBe(true)
  })
})

describe('useTableQuery · 诚实', () => {
  it('⭐ 取数失败 ⇒ error 如实上报: 不清空旧数据, total 不变成 0', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    await act(async () => calls[0].d.resolve({ items: [{ id: 'a' }], total: 9 }))
    act(() => result.current.setPage(2))

    await act(async () => calls[1].d.reject(new Error('网络异常')))

    expect(result.current.error).toBe('网络异常')
    expect(result.current.loading).toBe(false)
    expect(result.current.items).toEqual([{ id: 'a' }])
    expect(result.current.total).toBe(9)
  })

  it('错误态点重试 (reload) ⇒ 用同一参数重取, 成功后清掉 error', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    await act(async () => calls[0].d.reject(new Error('网络异常')))

    act(() => result.current.reload())
    expect(calls).toHaveLength(2)
    expect(calls[1].query).toEqual(calls[0].query)

    await act(async () => calls[1].d.resolve(ok('a')))
    await waitFor(() => expect(result.current.error).toBeNull())
    expect(result.current.items).toEqual([{ id: 'a' }])
  })

  it('非 Error 的失败原因也能变成可读文案', async () => {
    const { calls, fetcher } = scriptedFetcher()
    const { result } = renderHook(() => useTableQuery<Query, Row>({ fetcher }))
    await act(async () => calls[0].d.reject('超时'))
    expect(result.current.error).toBe('超时')
  })
})

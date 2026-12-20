/**
 * ============================================================
 * hooks/useTableQuery.ts — 列表页取数 (分页 + 检索 + 竞态)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 23:
 *   一个 hook 管列表页的三件事, 页面不再各写一遍:
 *     · 分页与检索参数 (page / pageSize / search) + 筛选条件;
 *     · 取数: 每次新请求**中断**上一次 (AbortController), 并用序号丢弃迟到的旧响应
 *       (中断只是省流量, 序号才是正确性的保证 —— fetcher 不一定理会 signal);
 *     · 「取不到」如实上报: error 有值就是取不到, 不清空旧数据也不假装是空表
 *       (判相与展示在 <DataTable> 里做)。
 *
 * ⭐ 检索词是**提交制** (配 <SearchInput>: 回车 / 清空才提交), 提交与换每页条数都回到第 1 页。
 *
 * ⚠️ filters 与 fetcher 必须是**稳定引用** (useMemo / useState / 模块级函数):
 *    每次渲染新建对象 = 每次渲染都重取。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

export const DEFAULT_PAGE_SIZE = 20

export interface TableParams {
  page: number
  pageSize: number
  search: string
}

export interface TablePage<T> {
  items: T[]
  total: number
}

/** 列表查询的完整参数: 分页 + 检索 + 该列表自己的筛选字段。 */
export type TableQuery<P extends TableParams> = P

export interface UseTableQueryOptions<P extends TableParams, T> {
  /** 取数函数: 收到完整查询参数和一个 AbortSignal (被新请求 / 卸载中断)。 */
  fetcher: (params: P, signal: AbortSignal) => Promise<TablePage<T>>
  /** 筛选条件 (查询参数里除分页与检索之外的部分); 引用变化 ⇒ 回到第 1 页重取。 */
  filters?: Filters<P>
  initialSearch?: string
  initialPageSize?: number
}

export interface UseTableQueryResult<P extends TableParams, T> {
  items: T[]
  /** 总条数; 一次都没取到过是 null (不是 0)。 */
  total: number | null
  loading: boolean
  error: string | null
  page: number
  pageSize: number
  search: string
  /** 上一次**成功**取数用的参数 (导出 / 深链复算用); 没成功过是 null。 */
  params: P | null
  setPage: (page: number) => void
  /** 换每页条数 ⇒ 回到第 1 页。 */
  setPageSize: (pageSize: number) => void
  /** 提交检索词 (回车 / 清空); 与当前不同 ⇒ 回到第 1 页。空串 = 清除检索。 */
  setSearch: (search: string) => void
  /** 用当前参数重取 (错误态的「重试」)。 */
  reload: () => void
}

const NO_ITEMS: never[] = []

type Filters<P extends TableParams> = Omit<P, keyof TableParams>

export function useTableQuery<P extends TableParams, T = unknown>({
  fetcher,
  filters,
  initialSearch = '',
  initialPageSize = DEFAULT_PAGE_SIZE,
}: UseTableQueryOptions<P, T>): UseTableQueryResult<P, T> {
  // ⚠️ 页码与「它是为哪一份筛选条件设的」绑在一起: 筛选条件一变, 页码在**渲染期**
  //   就派生成 1 (不靠另一个 effect 去重置 —— 那会让取数 effect 先拿着旧页码发一次请求)。
  const [pageState, setPageState] = useState<{ page: number; forFilters: Filters<P> | undefined }>({
    page: 1,
    forFilters: filters,
  })
  const page = pageState.forFilters === filters ? pageState.page : 1
  const [pageSize, setPageSizeState] = useState(initialPageSize)
  const [search, setSearchState] = useState(initialSearch)
  const [items, setItems] = useState<T[]>(NO_ITEMS)
  const [total, setTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [params, setParams] = useState<P | null>(null)
  const [tick, setTick] = useState(0)

  const seq = useRef(0)
  const controller = useRef<AbortController | null>(null)

  useEffect(() => {
    const mySeq = ++seq.current
    controller.current?.abort()
    const ac = new AbortController()
    controller.current = ac
    setLoading(true)
    const query = { ...filters, page, pageSize, search } as P
    fetcher(query, ac.signal)
      .then((res) => {
        if (mySeq !== seq.current) return
        setItems(res.items)
        setTotal(res.total)
        setError(null)
        setParams(query)
      })
      .catch((e: unknown) => {
        if (mySeq !== seq.current || ac.signal.aborted) return
        setError(e instanceof Error ? e.message : String(e))
      })
      .finally(() => {
        if (mySeq === seq.current) setLoading(false)
      })
    return () => ac.abort()
  }, [fetcher, page, pageSize, search, filters, tick])

  const setPage = useCallback(
    (next: number) => setPageState({ page: next, forFilters: filters }),
    [filters],
  )
  const setPageSize = useCallback(
    (next: number) => {
      setPageSizeState(next)
      setPageState({ page: 1, forFilters: filters })
    },
    [filters],
  )
  const setSearch = useCallback(
    (next: string) => {
      setSearchState((prev) => {
        if (prev !== next) setPageState({ page: 1, forFilters: filters })
        return next
      })
    },
    [filters],
  )
  const reload = useCallback(() => setTick((t) => t + 1), [])

  return useMemo(
    () => ({
      items,
      total,
      loading,
      error,
      page,
      pageSize,
      search,
      params,
      setPage,
      setPageSize,
      setSearch,
      reload,
    }),
    [items, total, loading, error, page, pageSize, search, params, setPage, setPageSize, setSearch, reload],
  )
}

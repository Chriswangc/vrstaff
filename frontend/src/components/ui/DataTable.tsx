/**
 * ============================================================
 * ui/DataTable.tsx — 数据表 (页面模板原语 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23:
 *   表头 48 / 行高 60 / 正文 14 (样式在 styles/ui.css); 行点击开详情抽屉;
 *   深链落地的那一行高亮。
 *
 * ⭐⭐ 「取不到」与「没有」是两件事 (fetchState 纪律):
 *   请求挂了 ⇒ **整张表换成错误态** (带「重试」), 不拿上一次的旧数据冒充现状;
 *   取到了但是空 ⇒ 空态。判相在本组件里做 (fetchPhase), 页面只传 loading / error / 数据。
 *
 * ⚠️ 分页不在这里 —— 列表页用 <Pagination> (20 / 50 / 100), 本组件默认关掉 antd 自带的分页。
 */

import type { ReactNode } from 'react'
import { Table } from 'antd'
import type { TableProps } from 'antd'
import { fetchPhase } from '../fetchState'
import FetchNotice from '../FetchNotice'
import PageEmpty from '../PageEmpty'

type RowKey<T> = NonNullable<TableProps<T>['rowKey']>

function keyOf<T>(rowKey: RowKey<T>, record: T): string {
  if (typeof rowKey === 'function') return String(rowKey(record))
  return String((record as Record<string, unknown>)[rowKey as string])
}

export interface DataTableProps<T>
  extends Omit<
    TableProps<T>,
    'dataSource' | 'loading' | 'locale' | 'className' | 'onRow' | 'rowKey' | 'pagination'
  > {
  rowKey: RowKey<T>
  dataSource: T[]
  loading?: boolean
  /** 取数失败的原因; 有值 ⇒ 整张表换成错误态。 */
  error?: string | null
  onRetry?: () => void
  /** 空表的主文案。 */
  emptyText?: ReactNode
  /** 空表的补充说明 (「试试换个检索词」这类)。 */
  emptyDescription?: ReactNode
  /** 行点击 (点了开详情抽屉的列表才传; 传了行才有手型与键盘可达性由页面自行负责)。 */
  onRowClick?: (record: T) => void
  /** 高亮行的 rowKey 值 (深链落地的那一行)。 */
  highlightKey?: string | null
  /** 行附加样式 (例如高风险动作高亮); 与点击态、深链高亮自动合并。 */
  rowClassName?: (record: T) => string
  /** antd 自带分页; 缺省关闭 (列表页用 <Pagination>)。 */
  pagination?: TableProps<T>['pagination']
  testId?: string
}

export default function DataTable<T extends object>({
  dataSource,
  rowKey,
  loading = false,
  error = null,
  onRetry,
  emptyText,
  emptyDescription,
  onRowClick,
  highlightKey,
  rowClassName,
  pagination,
  testId = 'ui-data-table',
  ...rest
}: DataTableProps<T>) {
  const phase = fetchPhase({ loading, error, count: dataSource.length })
  if (phase === 'error') {
    return <FetchNotice phase="error" error={error} onRetry={onRetry} />
  }
  return (
    <div className="ui-table" data-testid={testId}>
      <Table<T>
        {...rest}
        rowKey={rowKey}
        dataSource={dataSource}
        loading={loading}
        pagination={pagination ?? false}
        rowClassName={(record) =>
          [
            rowClassName?.(record) ?? '',
            onRowClick ? 'ui-table-row-clickable' : '',
            highlightKey != null && keyOf(rowKey, record) === highlightKey
              ? 'ui-table-row-highlighted'
              : '',
          ]
            .filter(Boolean)
            .join(' ')
        }
        onRow={onRowClick ? (record) => ({ onClick: () => onRowClick(record) }) : undefined}
        locale={{
          emptyText: (
            <PageEmpty size="panel" description={emptyDescription ?? emptyText ?? '暂无记录'} />
          ),
        }}
      />
    </div>
  )
}

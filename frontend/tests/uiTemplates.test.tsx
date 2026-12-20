/**
 * ============================================================
 * uiTemplates.test.tsx — 页面模板原语 (components/ui/*, M04 · DocCRM 对齐)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04: 「每个原语有 vitest」。
 *   这里守的是**行为**, 不是长相 (长相由 CSS 守卫与 design-taste 管):
 *     · 页头: 标题必须是 h1 (一个页面一个), 没传的槽不渲染;
 *     · 工具栏: 是一个有名称的 region, 筛选与操作两个槽分开;
 *     · 检索框: 打字不检索, 回车 / 清空才提交 (提交制);
 *     · 数据表: **取不到 ⇒ 整表换成错误态**, 空才是空态; 行点击; 深链行高亮;
 *     · 表单弹窗: 提交中禁止关闭 (Esc / 关闭钮 / 取消三条路都锁); 点遮罩永远不关;
 *     · 分页: 20 / 50 / 100 与「共 N 条」;
 *     · 状态标签: 色档走 data-tone, 分档规则与 DocCRM 一致。
 */

import { describe, it, expect, vi } from 'vitest'
import type { ReactNode } from 'react'
import { useState } from 'react'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import {
  AppPageHeader,
  DataTable,
  FormDialog,
  FormGrid,
  FormGridWide,
  PAGE_SIZE_OPTIONS,
  PageContainer,
  PageToolbar,
  Pagination,
  Panel,
  SearchInput,
  StatusTag,
  resolveApprovalTone,
  resolveStatusTone,
} from '../src/components/ui'

/** 与 main.tsx 同款外壳: 中文 locale (按钮 / 分页文案) + antd App 上下文。 */
function renderUi(ui: ReactNode) {
  return render(
    <ConfigProvider locale={zhCN}>
      <AntApp>{ui}</AntApp>
    </ConfigProvider>,
  )
}

describe('AppPageHeader · 页头', () => {
  it('标题是 h1; 说明与操作各在其位', () => {
    renderUi(
      <AppPageHeader title="客户管理" description="管理全部客户" actions={<button>新建客户</button>} />,
    )
    const heading = screen.getByRole('heading', { level: 1 })
    expect(heading).toHaveTextContent('客户管理')
    expect(screen.getByText('管理全部客户')).toHaveClass('ui-page-header__description')
    expect(screen.getByRole('button', { name: '新建客户' }).parentElement).toHaveClass(
      'ui-page-header__actions',
    )
  })

  it('没传的槽不渲染 (不留下空盒子)', () => {
    const { container } = renderUi(<AppPageHeader title="设置" />)
    expect(container.querySelector('.ui-page-header__description')).toBeNull()
    expect(container.querySelector('.ui-page-header__actions')).toBeNull()
  })
})

describe('PageToolbar · 工具栏', () => {
  it('是一个有名称的 region; 筛选与操作是两个分开的槽', () => {
    renderUi(
      <PageToolbar
        label="客户筛选"
        filters={<input aria-label="关键字" />}
        actions={<button>删除所选</button>}
      />,
    )
    const region = screen.getByRole('region', { name: '客户筛选' })
    expect(region).toHaveClass('ui-toolbar')
    expect(screen.getByLabelText('关键字').parentElement).toHaveClass('ui-toolbar__filters')
    expect(screen.getByRole('button', { name: '删除所选' }).parentElement).toHaveClass(
      'ui-toolbar__actions',
    )
  })

  it('不传名称时用通用名称 (读屏仍能识别它是一个区域)', () => {
    renderUi(<PageToolbar filters={<span>筛选</span>} />)
    expect(screen.getByRole('region', { name: '筛选与操作' })).toBeInTheDocument()
  })
})

function SearchHarness({ onChange, onSearch }: { onChange: (v: string) => void; onSearch: (v: string) => void }) {
  const [value, setValue] = useState('')
  return (
    <SearchInput
      value={value}
      placeholder="搜索客户名称"
      onChange={(v) => {
        setValue(v)
        onChange(v)
      }}
      onSearch={onSearch}
    />
  )
}

describe('SearchInput · 检索框 (提交制)', () => {
  it('打字只更新输入框, 不触发检索', () => {
    const onChange = vi.fn()
    const onSearch = vi.fn()
    renderUi(<SearchHarness onChange={onChange} onSearch={onSearch} />)

    fireEvent.change(screen.getByPlaceholderText('搜索客户名称'), { target: { value: '华' } })

    expect(onChange).toHaveBeenCalledWith('华')
    expect(onSearch).not.toHaveBeenCalled()
  })

  it('回车才提交, 且去掉首尾空白', () => {
    const onSearch = vi.fn()
    renderUi(<SearchHarness onChange={() => {}} onSearch={onSearch} />)
    const input = screen.getByPlaceholderText('搜索客户名称')
    fireEvent.change(input, { target: { value: '  华东  ' } })

    fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', keyCode: 13 })

    expect(onSearch).toHaveBeenCalledWith('华东')
  })

  it('点清空 ⇒ 提交空串 (列表回到未检索)', async () => {
    const onSearch = vi.fn()
    renderUi(<SearchHarness onChange={() => {}} onSearch={onSearch} />)
    const input = screen.getByPlaceholderText('搜索客户名称')
    fireEvent.change(input, { target: { value: '华东' } })

    const clear = await screen.findByRole('button', { name: 'close-circle' })
    fireEvent.click(clear)

    expect(onSearch).toHaveBeenLastCalledWith('')
  })

  it('placeholder 同时是无障碍名称; 显式 ariaLabel 优先', () => {
    renderUi(<SearchInput value="" onChange={() => {}} onSearch={() => {}} placeholder="搜索客户名称" />)
    expect(screen.getByLabelText('搜索客户名称')).toBeInTheDocument()

    renderUi(
      <SearchInput
        value=""
        onChange={() => {}}
        onSearch={() => {}}
        placeholder="搜索"
        ariaLabel="按客户名称检索"
      />,
    )
    expect(screen.getByLabelText('按客户名称检索')).toBeInTheDocument()
  })
})

describe('StatusTag · 状态标签', () => {
  it('色档走 data-tone; 缺省 default (中性灰)', () => {
    renderUi(
      <>
        <StatusTag>已转化</StatusTag>
        <StatusTag tone="success">已签约</StatusTag>
      </>,
    )
    const tags = screen.getAllByTestId('ui-status-tag')
    expect(tags[0]).toHaveAttribute('data-tone', 'default')
    expect(tags[1]).toHaveAttribute('data-tone', 'success')
    expect(tags[1]).toHaveTextContent('已签约')
  })

  it('外部 className 原样保留', () => {
    renderUi(<StatusTag className="crm-list-status">待处理</StatusTag>)
    expect(screen.getByTestId('ui-status-tag')).toHaveClass('ui-status', 'crm-list-status')
  })

  it('resolveStatusTone 按 DocCRM 的集合归属分档 (不按前缀猜)', () => {
    expect(resolveStatusTone('WON')).toBe('success')
    expect(resolveStatusTone('paid')).toBe('success')
    expect(resolveStatusTone('OVERDUE')).toBe('danger')
    expect(resolveStatusTone('AT_RISK')).toBe('warning')
    expect(resolveStatusTone('PENDING')).toBe('warning')
    expect(resolveStatusTone('CANCELLED')).toBe('default')
    expect(resolveStatusTone('IN_PROGRESS')).toBe('primary')
    expect(resolveStatusTone('')).toBe('default')
    expect(resolveStatusTone(null)).toBe('default')
    expect(resolveStatusTone(undefined)).toBe('default')
  })

  it('resolveApprovalTone: 通过 / 驳回 / 待处理 / 其余中性', () => {
    expect(resolveApprovalTone('APPROVED')).toBe('success')
    expect(resolveApprovalTone('REJECTED')).toBe('danger')
    expect(resolveApprovalTone('PENDING')).toBe('warning')
    expect(resolveApprovalTone('WITHDRAWN')).toBe('default')
  })
})

describe('FormGrid · 表单栅格', () => {
  it('默认两列; columns=1 收成一列; FormGridWide 占满整行', () => {
    const { container } = renderUi(
      <FormGrid>
        <input aria-label="名称" />
        <input aria-label="电话" />
        <FormGridWide>
          <textarea aria-label="备注" />
        </FormGridWide>
      </FormGrid>,
    )
    const grid = screen.getByTestId('ui-form-grid')
    expect(grid).toHaveAttribute('data-columns', '2')
    expect(screen.getByLabelText('备注').parentElement).toHaveClass('ui-form-grid__wide')
    expect(container.querySelector('[data-columns="1"]')).toBeNull()
  })

  it('columns=1 写进 data-columns (样式层据此收成一列)', () => {
    renderUi(
      <FormGrid columns={1}>
        <input aria-label="名称" />
      </FormGrid>,
    )
    expect(screen.getByTestId('ui-form-grid')).toHaveAttribute('data-columns', '1')
  })
})

interface Customer {
  id: string
  name: string
}

const CUSTOMER_COLUMNS = [{ title: '名称', dataIndex: 'name', key: 'name' }]
const CUSTOMERS: Customer[] = [
  { id: 'c1', name: '华东重工' },
  { id: 'c2', name: '南方的风电' },
]

describe('DataTable · 数据表', () => {
  it('渲染各行; 默认不带 antd 自带分页 (列表页用 <Pagination>)', () => {
    const { container } = renderUi(
      <DataTable rowKey="id" dataSource={CUSTOMERS} columns={CUSTOMER_COLUMNS} />,
    )
    expect(screen.getByText('华东重工')).toBeInTheDocument()
    expect(screen.getByText('南方的风电')).toBeInTheDocument()
    expect(container.querySelector('.ant-table-pagination')).toBeNull()
  })

  it('⭐ 取不到 ⇒ 整张表换成错误态 (带重试), 不拿旧数据冒充现状', () => {
    const onRetry = vi.fn()
    renderUi(
      <DataTable
        rowKey="id"
        dataSource={CUSTOMERS}
        columns={CUSTOMER_COLUMNS}
        error="网络异常"
        onRetry={onRetry}
      />,
    )
    expect(screen.queryByText('华东重工')).toBeNull()
    const notice = screen.getByTestId('fetch-notice')
    expect(notice).toHaveAttribute('data-phase', 'error')
    expect(notice).toHaveTextContent('网络异常')

    fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('取到了但是空 ⇒ 空态文案 (与「取不到」是两件事)', () => {
    renderUi(
      <DataTable rowKey="id" dataSource={[]} columns={CUSTOMER_COLUMNS} emptyText="还没有客户" />,
    )
    expect(screen.queryByTestId('fetch-notice')).toBeNull()
    expect(screen.getByText('还没有客户')).toBeInTheDocument()
  })

  it('行点击 ⇒ onRowClick(记录)', () => {
    const onRowClick = vi.fn()
    renderUi(
      <DataTable
        rowKey="id"
        dataSource={CUSTOMERS}
        columns={CUSTOMER_COLUMNS}
        onRowClick={onRowClick}
      />,
    )
    fireEvent.click(screen.getByText('华东重工'))
    expect(onRowClick).toHaveBeenCalledWith(CUSTOMERS[0])
  })

  it('highlightKey ⇒ 那一行带高亮类 (深链落地); 其余行不带', () => {
    renderUi(
      <DataTable rowKey="id" dataSource={CUSTOMERS} columns={CUSTOMER_COLUMNS} highlightKey="c2" />,
    )
    const row = screen.getByText('南方的风电').closest('tr')
    expect(row).toHaveClass('ui-table-row-highlighted')
    expect(screen.getByText('华东重工').closest('tr')).not.toHaveClass('ui-table-row-highlighted')
  })

  it('rowKey 是函数时高亮也认得 (记录的键不在顶层字段上)', () => {
    const nested = [{ meta: { key: 'n1' }, name: '嵌套键' }]
    renderUi(
      <DataTable
        rowKey={(r) => r.meta.key}
        dataSource={nested}
        columns={[{ title: '名称', dataIndex: 'name', key: 'name' }]}
        highlightKey="n1"
      />,
    )
    expect(screen.getByText('嵌套键').closest('tr')).toHaveClass('ui-table-row-highlighted')
  })
})

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

describe('FormDialog · 表单弹窗', () => {
  it('标题与正文都在; 页脚「取消」在左、「保存」在右', () => {
    renderUi(
      <FormDialog open title="新建客户" onCancel={() => {}} onOk={() => {}}>
        <input aria-label="客户名称" />
      </FormDialog>,
    )
    expect(screen.getByText('新建客户')).toBeInTheDocument()
    expect(screen.getByLabelText('客户名称')).toBeInTheDocument()
    const [first, second] = screen
      .getAllByTestId('ui-form-dialog-footer')
      .flatMap((el) => [...el.querySelectorAll('button')])
    expect(first).toHaveTextContent(/取\s*消/)
    expect(second).toHaveTextContent(/保\s*存/)
  })

  it('点保存 ⇒ onOk; 返回的 Promise 结束前保存转圈、取消禁用', async () => {
    const d = deferred<void>()
    const onOk = vi.fn(() => d.promise)
    renderUi(<FormDialog open title="新建客户" onCancel={() => {}} onOk={onOk} />)

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }))

    await waitFor(() => expect(screen.getByRole('button', { name: /保\s*存/ })).toHaveClass('ant-btn-loading'))
    expect(screen.getByRole('button', { name: /取\s*消/ })).toBeDisabled()

    await act(async () => {
      d.resolve()
    })

    expect(onOk).toHaveBeenCalledTimes(1)
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /保\s*存/ })).not.toHaveClass('ant-btn-loading'),
    )
    expect(screen.getByRole('button', { name: /取\s*消/ })).toBeEnabled()
  })

  it('⭐ 提交中禁止关闭: Esc 无效、关闭钮隐藏、取消禁用', () => {
    const onCancel = vi.fn()
    renderUi(
      <FormDialog open busy title="新建客户" onCancel={onCancel} onOk={() => {}} />,
    )
    // ⚠️ rc-dialog 的 Esc 监听挂在弹窗面板 (.ant-modal) 上, 不是遮罩层 ——
    //   对空闲态的同一操作在下面那条用例里证明「真的能关」, 这里才证明「提交中关不掉」。
    fireEvent.keyDown(document.querySelector('.ant-modal')!, { key: 'Escape', code: 'Escape', keyCode: 27 })

    expect(onCancel).not.toHaveBeenCalled()
    expect(document.querySelector('.ant-modal-close')).toBeNull()
    expect(screen.getByRole('button', { name: /取\s*消/ })).toBeDisabled()
  })

  it('空闲时 Esc / 关闭钮 / 取消都能关', () => {
    const onCancel = vi.fn()
    renderUi(<FormDialog open title="新建客户" onCancel={onCancel} onOk={() => {}} />)

    fireEvent.keyDown(document.querySelector('.ant-modal')!, { key: 'Escape', code: 'Escape', keyCode: 27 })
    fireEvent.click(document.querySelector('.ant-modal-close')!)
    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }))

    expect(onCancel).toHaveBeenCalledTimes(3)
  })

  it('点遮罩永远不关 (表单填到一半不会被误触吃掉)', () => {
    const onCancel = vi.fn()
    renderUi(<FormDialog open title="新建客户" onCancel={onCancel} onOk={() => {}} />)
    fireEvent.click(document.querySelector('.ant-modal-wrap')!)
    expect(onCancel).not.toHaveBeenCalled()
  })

  it('okDisabled ⇒ 保存不可点; 自定义按钮文案生效', () => {
    const onOk = vi.fn()
    renderUi(
      <FormDialog
        open
        title="删除确认"
        onCancel={() => {}}
        onOk={onOk}
        okDisabled
        confirmText="删除"
        cancelText="再想想"
      />,
    )
    expect(screen.getByRole('button', { name: /删\s*除/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: '再想想' })).toBeInTheDocument()
  })

  it('onOk 抛错 ⇒ 转圈收回 (不卡死), 错误不向外冒泡', async () => {
    const onOk = vi.fn(() => Promise.reject(new Error('保存失败')))
    renderUi(<FormDialog open title="新建客户" onCancel={() => {}} onOk={onOk} />)

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }))

    await waitFor(() =>
      expect(screen.getByRole('button', { name: /保\s*存/ })).not.toHaveClass('ant-btn-loading'),
    )
  })
})

describe('Pagination · 分页', () => {
  it('显示「共 N 条」; 每页 20 / 50 / 100; 翻页回调带回页码与每页条数', async () => {
    const onChange = vi.fn()
    renderUi(<Pagination page={1} pageSize={20} total={96} onChange={onChange} />)

    expect(screen.getByTestId('ui-pagination')).toHaveTextContent('共 96 条')
    expect(PAGE_SIZE_OPTIONS).toEqual([20, 50, 100])

    fireEvent.click(screen.getByTitle('2'))
    expect(onChange).toHaveBeenCalledWith(2, 20)
  })

  it('换每页条数 ⇒ 回调带回新的每页条数 (页面负责回到第 1 页)', async () => {
    const onChange = vi.fn()
    const { container } = renderUi(<Pagination page={1} pageSize={20} total={300} onChange={onChange} />)
    fireEvent.mouseDown(container.querySelector('.ant-pagination-options .ant-select-selector')!)
    // antd 的切换器把选项写成「50 条/页」
    fireEvent.click((await screen.findByText(/^50\s*条\/页$/)).closest('.ant-select-item-option')!)
    expect(onChange).toHaveBeenCalledWith(1, 50)
  })

  it('只有一个可选项 ⇒ 不显示切换器 (固定每页条数的列表)', () => {
    const { container } = renderUi(
      <Pagination page={1} pageSize={20} total={40} onChange={() => {}} pageSizeOptions={[20]} />,
    )
    expect(container.querySelector('.ant-pagination-options')).toBeNull()
  })
})

describe('PageContainer / Panel · 容器', () => {
  it('页面容器与卡片面板各有可断言的标记', () => {
    renderUi(
      <PageContainer>
        <Panel>内容</Panel>
      </PageContainer>,
    )
    expect(screen.getByTestId('ui-page')).toHaveClass('ui-page')
    const panel = screen.getByTestId('ui-panel')
    expect(panel).toHaveClass('ui-panel')
    expect(panel).toHaveTextContent('内容')
  })
})

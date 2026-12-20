/**
 * ============================================================
 * uiDetailDrawer.test.tsx — 详情抽屉与 URL 的双向同步 (页面模板 · M04)
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13:
 *   详情抽屉 880px、非模态、不抢焦点、`?detail=<id>` 可深链。
 *
 * 守的性质 (每条对应一次真实的失败模式):
 *   ① 打开 ⇒ URL 写入 ?detail=<id> (push, 不是 replace ⇒ 浏览器后退 = 关抽屉);
 *   ② 关闭 ⇒ 摘掉 detail, **页面自己的查询参数不动** (stage / page 这类不能被顺手抹掉);
 *   ③ 浏览器后退把 detail 带走 ⇒ 抽屉跟着关 (URL 是真相, 抽屉不能赖着);
 *   ④ 深链落地 ⇒ 页面收到 onDeepLink(id); 页面打开 ⇒ detail 保留;
 *      **只有页面明确回 false (记录不存在) 才摘掉** —— 抽屉不许自己「关着就摘」,
 *      否则那次异步导航会在页面加载完、抽屉打开之后才到, 把刚打开的抽屉关掉;
 *   ⑤ 非模态: 没有遮罩; 不抢焦点: 打开后焦点还在原来的位置; Esc 关。
 */

import { describe, it, expect, vi } from 'vitest'
import { useState } from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom'
import { DetailDrawer } from '../src/components/ui'

function LocationProbe() {
  const loc = useLocation()
  return <output data-testid="loc">{loc.pathname + loc.search}</output>
}

function BackButton() {
  const navigate = useNavigate()
  return (
    <button type="button" onClick={() => navigate(-1)}>
      back
    </button>
  )
}

/** 页面对深链的裁决。 */
type DeepLink = 'open' | 'missing' | 'async-missing'

interface HarnessProps {
  onClose: () => void
  onDeepLink?: (id: string) => void
  deepLink?: DeepLink
  /** 不传 detailId (不同步 URL 的用法)。 */
  noId?: boolean
}

function Harness({ onClose, onDeepLink, deepLink, noId = false }: HarnessProps) {
  const [open, setOpen] = useState(false)
  const [detailId, setDetailId] = useState<string | null>(null)
  const openWith = (id: string) => {
    setDetailId(id)
    setOpen(true)
  }
  const handleDeepLink = (id: string): boolean | Promise<boolean> => {
    onDeepLink?.(id)
    if (deepLink === 'open') {
      openWith(id)
      return true
    }
    if (deepLink === 'async-missing') return Promise.resolve(false)
    return false
  }
  return (
    <>
      <button type="button" data-testid="open-c1" onClick={() => openWith('c1')}>
        打开 c1
      </button>
      <button type="button" data-testid="open-c2" onClick={() => openWith('c2')}>
        打开 c2
      </button>
      <button type="button" data-testid="close" onClick={() => setOpen(false)}>
        关闭
      </button>
      <BackButton />
      <DetailDrawer
        open={open}
        detailId={noId ? undefined : detailId}
        onClose={() => {
          setOpen(false)
          onClose()
        }}
        onDeepLink={deepLink ? handleDeepLink : undefined}
        title="客户详情"
      >
        <p>抽屉正文</p>
      </DetailDrawer>
    </>
  )
}

function renderAt(url: string, props: HarnessProps) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <LocationProbe />
      <Harness {...props} />
    </MemoryRouter>,
  )
}

const loc = () => screen.getByTestId('loc').textContent

describe('DetailDrawer · 与 URL 双向同步', () => {
  it('⭐ 打开 ⇒ URL 写入 ?detail=<id>; 浏览器后退 = 关抽屉', async () => {
    const onClose = vi.fn()
    renderAt('/crm/customers', { onClose })

    fireEvent.click(screen.getByTestId('open-c1'))
    await waitFor(() => expect(loc()).toBe('/crm/customers?detail=c1'))
    expect(onClose).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'back' }))

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    expect(loc()).toBe('/crm/customers')
  })

  it('⭐ 关闭 ⇒ 摘掉 detail, 页面自己的查询参数不动', async () => {
    const onClose = vi.fn()
    renderAt('/crm/customers?stage=won&page=2', { onClose })

    fireEvent.click(screen.getByTestId('open-c1'))
    await waitFor(() => expect(loc()).toContain('detail=c1'))
    expect(loc()).toContain('stage=won')
    expect(loc()).toContain('page=2')

    fireEvent.click(screen.getByTestId('close'))

    await waitFor(() => expect(loc()).toBe('/crm/customers?stage=won&page=2'))
  })

  it('换一条记录 ⇒ detail 换值 (不会叠出两个 detail)', async () => {
    renderAt('/crm/customers', { onClose: () => {} })
    fireEvent.click(screen.getByTestId('open-c1'))
    await waitFor(() => expect(loc()).toBe('/crm/customers?detail=c1'))

    fireEvent.click(screen.getByTestId('open-c2'))

    await waitFor(() => expect(loc()).toBe('/crm/customers?detail=c2'))
    expect(loc()?.match(/detail=/g)).toHaveLength(1)
  })

  it('⭐ 深链落地: 页面收到 onDeepLink(id) 并打开 ⇒ detail 保留在 URL 上 (抽屉不许自己摘掉)', async () => {
    const onDeepLink = vi.fn()
    renderAt('/crm/customers?detail=c9', { onClose: () => {}, onDeepLink, deepLink: 'open' })

    expect(onDeepLink).toHaveBeenCalledWith('c9')
    await screen.findByText('抽屉正文')
    // 等过一轮渲染, 确认没有「迟到的那次导航」把 detail 摘掉或把抽屉关掉
    await new Promise((r) => setTimeout(r, 50))
    expect(loc()).toBe('/crm/customers?detail=c9')
    expect(screen.getByText('抽屉正文')).toBeInTheDocument()
  })

  it('深链指向的记录不存在 (页面回 false) ⇒ 摘掉 detail, 只通知一次', async () => {
    const onDeepLink = vi.fn()
    renderAt('/crm/customers?detail=ghost', { onClose: () => {}, onDeepLink, deepLink: 'missing' })

    await waitFor(() => expect(loc()).toBe('/crm/customers'))
    expect(onDeepLink).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('抽屉正文')).toBeNull()
  })

  it('页面异步判定记录不存在 (回 false 的 Promise) ⇒ 同样摘掉', async () => {
    renderAt('/crm/customers?detail=ghost', {
      onClose: () => {},
      deepLink: 'async-missing',
    })
    await waitFor(() => expect(loc()).toBe('/crm/customers'))
  })

  it('页面没接 onDeepLink ⇒ URL 不动 (不替页面做决定)', async () => {
    renderAt('/crm/customers?detail=c9', { onClose: () => {} })
    await new Promise((r) => setTimeout(r, 50))
    expect(loc()).toBe('/crm/customers?detail=c9')
  })

  it('不传 detailId ⇒ 抽屉照常开关, URL 不动', async () => {
    renderAt('/crm/customers', { onClose: () => {}, noId: true })
    fireEvent.click(screen.getByTestId('open-c1'))
    await screen.findByText('抽屉正文')
    expect(loc()).toBe('/crm/customers')
  })
})

describe('DetailDrawer · 非模态与焦点', () => {
  it('没有遮罩 (开着抽屉, 左边的列表仍可点)', async () => {
    renderAt('/crm/customers', { onClose: () => {} })
    fireEvent.click(screen.getByTestId('open-c1'))
    await screen.findByText('抽屉正文')
    expect(document.querySelector('.ant-drawer-mask')).toBeNull()
  })

  it('不抢焦点: 打开后焦点还在触发它的按钮上; Esc 关', async () => {
    const onClose = vi.fn()
    renderAt('/crm/customers', { onClose })
    const trigger = screen.getByTestId('open-c1')
    trigger.focus()
    fireEvent.click(trigger)
    await screen.findByText('抽屉正文')

    expect(document.activeElement).toBe(trigger)

    fireEvent.keyDown(document, { key: 'Escape', code: 'Escape', keyCode: 27 })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('标题与额外操作渲染在抽屉头部', async () => {
    render(
      <MemoryRouter initialEntries={['/x']}>
        <DetailDrawer
          open
          onClose={() => {}}
          title="客户详情"
          extra={<button>编辑</button>}
          footer={<button>底部操作</button>}
        >
          <p>抽屉正文</p>
        </DetailDrawer>
      </MemoryRouter>,
    )
    expect(await screen.findByText('客户详情')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '编辑' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '底部操作' })).toBeInTheDocument()
  })
})

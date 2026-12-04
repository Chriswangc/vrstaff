/**
 * ============================================================
 * officeFitTrigger.test.tsx — 「场景晚于首帧出现 ⇒ 缩放仍然下发」守卫
 * ============================================================
 *
 * ⭐ 这是 2026-11-21 欠账修复的**根因守卫** (设计 P1-2 · 9 个工位一屏可见):
 *   浏览器级实测 (scrollHeight 1304 > clientHeight 952) 的真因不是
 *   "系数算错了", 而是**缩放从来没下发过**:
 *     · store 的初始态是 loading=false / employees=[] ⇒ 首帧渲染的是
 *       "名册里还没有员工"空态 ⇒ 首帧**根本没有场景**;
 *     · 而 ResizeObserver 盯的是**高度恒为 100% 的页面盒子**
 *       (内容从空态换成场景, 它一动不动) ⇒ 观测器永远不响。
 *   ⇒ 缩放系数永远停在 1 ⇒ 场景按自然高度排版 ⇒ 第三排被切掉。
 *
 * ⭐ 这条用例怎么在 jsdom 里验:
 *   jsdom 没有布局引擎 ⇒ 我们**自己编一套量得出来的尺寸**
 *   (给 HTMLElement.prototype 打补丁), 让组件能真的算出缩放系数;
 *   然后断言: 数据到达、场景出现之后, 页面上**确实下发了**缩放系数与占位高度。
 *   ⇒ 回到旧代码 (只在 mount 时算一次) 这条会红。
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import VirtualOffice from '../src/components/VirtualOffice'
import { useOfficeStore } from '../src/stores/office'
import type { OfficeEmployee } from '../src/api/office'

// ------------------------------------------------------------
// 假布局
// ------------------------------------------------------------

const ROOM_H = 1144
const ROOM_W = 1340
const PAGE_H = 952
const PAGE_W = 1340
const SCENE_TOP = 136

interface Rect {
  x: number
  y: number
  top: number
  left: number
  right: number
  bottom: number
  width: number
  height: number
}

function rect(top: number, height: number, width: number): Rect {
  return {
    x: 0,
    y: top,
    top,
    left: 0,
    right: width,
    bottom: top + height,
    width,
    height,
  }
}

const saved: Array<[string, PropertyDescriptor | undefined]> = []

function patchNumber(name: string, get: (el: HTMLElement) => number): void {
  const proto = HTMLElement.prototype as unknown as Record<string, unknown>
  saved.push([name, Object.getOwnPropertyDescriptor(proto, name)])
  Object.defineProperty(proto, name, {
    configurable: true,
    get(this: HTMLElement) {
      return get(this)
    },
  })
}

let originalRect: Element['getBoundingClientRect'] | null = null

function installFakeLayout(): void {
  patchNumber('offsetHeight', (el) => (el.classList.contains('office-room') ? ROOM_H : 0))
  patchNumber('offsetWidth', (el) => (el.classList.contains('office-room') ? ROOM_W : 0))
  patchNumber('clientHeight', (el) => (el.classList.contains('office-page') ? PAGE_H : 0))
  patchNumber('clientWidth', (el) => (el.classList.contains('office-page') ? PAGE_W : 0))

  originalRect = Element.prototype.getBoundingClientRect
  Element.prototype.getBoundingClientRect = function patched(this: Element): DOMRect {
    const el = this as HTMLElement
    if (el.classList.contains('office-page')) {
      return rect(0, PAGE_H, PAGE_W) as unknown as DOMRect
    }
    if (el.classList.contains('office-scene')) {
      return rect(SCENE_TOP, ROOM_H, PAGE_W) as unknown as DOMRect
    }
    return originalRect!.call(this)
  }
}

function restoreLayout(): void {
  for (const [name, descriptor] of saved) {
    const proto = HTMLElement.prototype as unknown as Record<string, unknown>
    if (descriptor) Object.defineProperty(proto, name, descriptor)
    else delete proto[name]
  }
  saved.length = 0
  if (originalRect) {
    Element.prototype.getBoundingClientRect = originalRect
    originalRect = null
  }
}

// ------------------------------------------------------------
// 夹具
// ------------------------------------------------------------

function emp(overrides: Partial<OfficeEmployee> = {}): OfficeEmployee {
  return {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '财务专员',
    description: '账务与结算',
    avatar: 'finance',
    work_state: 'running',
    waiting_approval_count: 0,
    active_task_count: 1,
    stats: { active: 1, done_7d: 3, failed_7d: 0 },
    current_task: null,
    last_action: null,
    capabilities: [],
    handoff_targets: [],
    ...overrides,
  }
}

async function mockOverview(employees: OfficeEmployee[]): Promise<void> {
  const api = await import('../src/api/office')
  vi.spyOn(api, 'listOffice').mockResolvedValue({
    employees,
    degraded: false,
    last_action_available: true,
    work_states: [],
  })
}

beforeEach(() => {
  useOfficeStore.setState({
    employees: [],
    loading: false,
    error: null,
    degraded: false,
    lastUpdatedAt: null,
    selectedEmployeeId: null,
    detail: null,
    loadingDetail: false,
    detailError: null,
  })
  vi.restoreAllMocks()
  installFakeLayout()
})

afterEach(() => {
  useOfficeStore.getState().stopPolling()
  restoreLayout()
})

// ------------------------------------------------------------
// 用例
// ------------------------------------------------------------

describe('⭐⭐⭐ 办公室缩放: 场景晚于首帧出现 ⇒ 缩放仍要下发 (设计 P1-2)', () => {
  it('⭐⭐⭐ 数据到达后, 页面上下发了缩放系数与占位高度 (不是停在 1)', async () => {
    await mockOverview([emp()])
    render(<VirtualOffice />)

    // 等工位渲染出来 (数据到了 ⇒ 场景出现了)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-finance')).toBeTruthy()
    })

    const page = document.querySelector('[data-testid="office-page"]') as HTMLElement
    expect(page, '办公室页面没渲染出来').toBeTruthy()

    await waitFor(() => {
      const scale = Number(page.style.getPropertyValue('--office-fit-scale'))
      expect(
        scale,
        '缩放系数没下发 (或仍是 1) ⇒ 场景按自然高度排版 ⇒ 第三排被切掉',
      ).toBeGreaterThan(0)
      expect(scale).toBeLessThan(1)
    })

    // 占位高度必须收掉 (transform 不改布局高度 ⇒ 不收就还是滚)
    const fitH = page.style.getPropertyValue('--office-fit-h')
    expect(fitH, '占位高度没下发 ⇒ 页面的 scrollHeight 不会降').toMatch(/^\d+px$/)
    const height = Number(fitH.replace('px', ''))
    expect(height).toBeGreaterThan(0)
    expect(height).toBeLessThan(ROOM_H)
    // 一屏装得下: 场景上缘 + 占位高度 ≤ 页面高度
    expect(SCENE_TOP + height).toBeLessThanOrEqual(PAGE_H)
  })

  it('⭐⭐ 「原始大小」把缩放撤掉 (占位高度回到 auto, 系数回到 1)', async () => {
    await mockOverview([emp()])
    render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByTestId('office-desk-finance')).toBeTruthy()
    })
    const page = document.querySelector('[data-testid="office-page"]') as HTMLElement
    await waitFor(() => {
      expect(Number(page.style.getPropertyValue('--office-fit-scale'))).toBeLessThan(1)
    })

    const btn = screen.getByTestId('office-fit-view')
    btn.click()

    await waitFor(() => {
      expect(page.style.getPropertyValue('--office-fit-scale')).toBe('1')
      expect(page.style.getPropertyValue('--office-fit-h')).toBe('auto')
    })
  })

  it('⭐⭐⭐ 窄屏(工位堆成一列)⇒ 不缩放, 「适应一屏」旋钮也不出现', async () => {
    // ⭐⭐ 2026-11-21 实测: 375px 下若照缩, 系数会被压到 **23%**
    //   ⇒ 整间办公室变成一条**细带**, 名牌缩到看不清
    //   ⇒ 那不是"一屏可见", 是"看不清"。
    //   ⇒ 窄屏只保留自然尺寸(页面滚动), 且**不摆**一个按了没反应的旋钮。
    const original = window.matchMedia
    window.matchMedia = ((query: string) => ({
      matches: true,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia
    try {
      await mockOverview([emp()])
      render(<VirtualOffice />)
      await waitFor(() => {
        expect(screen.getByTestId('office-desk-finance')).toBeTruthy()
      })
      const page = document.querySelector('[data-testid="office-page"]') as HTMLElement
      await waitFor(() => {
        expect(page.style.getPropertyValue('--office-fit-scale')).toBe('1')
        expect(page.style.getPropertyValue('--office-fit-h')).toBe('auto')
      })
      expect(
        screen.queryByTestId('office-fit-view'),
        '窄屏不该出现「适应一屏」旋钮 (那档宽度下缩放不会发生)',
      ).toBeFalsy()
    } finally {
      window.matchMedia = original
    }
  })
})

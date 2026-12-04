/**
 * ============================================================
 * officeFullscreen.test.tsx — 虚拟办公室「两层全屏」守卫
 * ============================================================
 *
 * 对应实现:
 *   hooks/useOfficeFullscreen.ts      ← 两层状态机(纯逻辑, 不碰 DOM 布局)
 *   components/VirtualOffice.tsx       ← 控件与结构
 *   styles/office.css                  ← 沉浸/全屏的布局规则
 *
 * ⭐ 本文件守的**不是**"按钮能点", 而是四条会**悄悄坏掉**的性质:
 *
 *   1. ⭐ 两层是**逐层**关系: ESC 退一层, 不是"一下全退"。
 *      从系统全屏退出来 ⇒ 落在**沉浸**层(而不是普通层) ——
 *      直接掉回普通层会让人以为"系统全屏把界面弄乱了"。
 *   2. ⭐ ESC 的归属: 抽屉开着时**让给抽屉**。
 *      两边都响应 ⇒ 按一次 ESC 既关抽屉又退出沉浸, 而用户只想关抽屉。
 *   3. ⭐ 沉浸态**不许**顺手删掉语义载体:
 *      降级横幅("状态未知 ≠ 空闲")与公告板必须在屏上;
 *      隐掉横幅 = 把一次判据不可信说成"一切正常"。
 *   4. ⭐ 退出路径必须**永远**存在:
 *      组件卸载时必须把 body 上的沉浸类摘掉 ——
 *      否则用户从沉浸态切到别的视图, 侧栏与顶栏会**永久消失**, 且无任何报错。
 *
 * ⚠️ 本文件只 import **已存在**的模块(VirtualOffice / store / hook),
 *   断言全部落在**渲染结果**上 ——
 *   这样"功能还没做"表现为**断言失败**, 而不是收集期的 import 报错。
 */

import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import VirtualOffice from '../src/components/VirtualOffice'
import { useOfficeStore } from '../src/stores/office'
import { useDrawerStore } from '../src/stores/drawer'
import { OFFICE_IMMERSIVE_BODY_CLASS } from '../src/hooks/useOfficeFullscreen'
import type { OfficeEmployee, OfficeEmployeeDetail } from '../src/api/office'

const SRC = join(__dirname, '..', 'src')
const OFFICE_CSS = readFileSync(join(SRC, 'styles', 'office.css'), 'utf8')

// ------------------------------------------------------------
// 夹具
// ------------------------------------------------------------

function emp(overrides: Partial<OfficeEmployee> = {}): OfficeEmployee {
  return {
    employee_id: 'it_support',
    display_name: 'IT 服务台',
    title: '技术支持工程师',
    description: '系统排障',
    avatar: 'it_support',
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

/** ⭐ 页面级测试走**真实数据通路**(mock api/office), 不往 store 里塞员工。 */
async function mockOverview(
  employees: OfficeEmployee[],
  extra: Partial<{ degraded: boolean; last_action_available: boolean }> = {},
) {
  const api = await import('../src/api/office')
  return vi.spyOn(api, 'listOffice').mockResolvedValue({
    employees,
    degraded: extra.degraded ?? false,
    last_action_available: extra.last_action_available ?? true,
    work_states: [],
  })
}

/** 抽屉详情接口(点工位时会打) */
async function mockDetail() {
  const api = await import('../src/api/office')
  // ⚠️ 8-J 类型检查: 原先这个 mock **只返了 5 个字段**, 缺 `degraded` /
  //   `active_tasks` / `recent_tasks` / `employee_id` 等 —— 抽屉组件读到的
  //   `degraded` 会是 undefined(假值) ⇒ **降级那条分支在这个测试里从没跑过**。
  //   ⇒ 现在按 `OfficeEmployeeDetail` 的完整契约返回(编译器会盯着字段名)。
  return vi
    .spyOn(api, 'getOfficeEmployee')
    .mockImplementation(async (id: string): Promise<OfficeEmployeeDetail> => ({
      ...emp({ employee_id: id }),
      duties: [],
      active_tasks: [],
      recent_tasks: [],
      actions: [],
      degraded: false,
    }))
}

/** 渲染并等到工位出现(= 数据到位) */
async function renderOffice(employees: OfficeEmployee[] = [emp()], degraded = false) {
  await mockOverview(employees, { degraded })
  await mockDetail()
  const result = render(<VirtualOffice />)
  await screen.findByTestId('office-desk-it_support')
  return result
}

/** 打开/关闭原生全屏能力(jsdom 默认没有) */
function setNativeFullscreenEnabled(value: boolean) {
  Object.defineProperty(document, 'fullscreenEnabled', { configurable: true, value })
}

/** 伪造 document.fullscreenElement(浏览器里是只读属性) */
function setFullscreenElement(value: Element | null) {
  Object.defineProperty(document, 'fullscreenElement', { configurable: true, value })
}

/** 根元素(= 全屏的目标) */
function page(): HTMLElement {
  return screen.getByTestId('office-page')
}

/** 根元素当前是否在沉浸层 */
function isImmersive(): boolean {
  return page().className.includes('office-page-immersive')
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
  document.body.classList.remove(OFFICE_IMMERSIVE_BODY_CLASS)
  setNativeFullscreenEnabled(false)
  setFullscreenElement(null)
})

afterEach(() => {
  useOfficeStore.getState().stopPolling()
  document.body.classList.remove(OFFICE_IMMERSIVE_BODY_CLASS)
  setNativeFullscreenEnabled(false)
  setFullscreenElement(null)
  delete (Element.prototype as any).requestFullscreen
  delete (Element.prototype as any).exitFullscreen
})

// ============================================================
// 一、⭐ 沉浸层(应用内)
// ============================================================

describe('⭐ 沉浸层(应用内)', () => {
  it('默认**不**在沉浸态, 且有一个明确的入口按钮', async () => {
    await renderOffice()
    expect(isImmersive()).toBe(false)
    expect(screen.getByTestId('office-immersive-toggle')).toBeTruthy()
  })

  it('点击沉浸 → 根元素带沉浸类, 且 body 上有沉浸类(藏外壳靠它)', async () => {
    await renderOffice()
    fireEvent.click(screen.getByTestId('office-immersive-toggle'))
    expect(isImmersive()).toBe(true)
    expect(document.body.classList.contains(OFFICE_IMMERSIVE_BODY_CLASS)).toBe(true)
  })

  it('再点一次 → 退出沉浸, 两个类都摘掉', async () => {
    await renderOffice()
    const toggle = screen.getByTestId('office-immersive-toggle')
    fireEvent.click(toggle)
    fireEvent.click(toggle)
    expect(isImmersive()).toBe(false)
    expect(document.body.classList.contains(OFFICE_IMMERSIVE_BODY_CLASS)).toBe(false)
  })

  it('Esc → 退出沉浸', async () => {
    await renderOffice()
    fireEvent.click(screen.getByTestId('office-immersive-toggle'))
    expect(isImmersive()).toBe(true)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(isImmersive()).toBe(false)
  })

  it('F → 切换沉浸(不需要先点按钮)', async () => {
    await renderOffice()
    fireEvent.keyDown(document, { key: 'f' })
    expect(isImmersive()).toBe(true)
    fireEvent.keyDown(document, { key: 'f' })
    expect(isImmersive()).toBe(false)
  })

  it('⭐ 在输入框里按 F **不**切换(打字不该把界面切了)', async () => {
    await renderOffice()
    const input = document.createElement('input')
    document.body.appendChild(input)
    try {
      fireEvent.keyDown(input, { key: 'f' })
      expect(isImmersive()).toBe(false)
    } finally {
      input.remove()
    }
  })

  it('⭐ 组件卸载时必须摘掉 body 的沉浸类(否则侧栏与顶栏会永久消失)', async () => {
    const { unmount } = await renderOffice()
    fireEvent.click(screen.getByTestId('office-immersive-toggle'))
    expect(document.body.classList.contains(OFFICE_IMMERSIVE_BODY_CLASS)).toBe(true)
    unmount()
    expect(
      document.body.classList.contains(OFFICE_IMMERSIVE_BODY_CLASS),
      '卸载后沉浸类没摘 ⇒ 切到别的视图后侧栏与顶栏永久消失, 且无任何报错',
    ).toBe(false)
  })
})

// ============================================================
// 二、⭐ 抽屉与 ESC 的归属
// ============================================================

describe('⭐ 抽屉与 ESC 的归属', () => {
  it('⭐ 抽屉开着时 Esc **不**退出沉浸(别抢抽屉的 ESC)', async () => {
    await renderOffice()
    // 打开抽屉(走真实通路: 点工位 → 请求打开该员工的抽屉)
    // ⭐ 2026-10-29: 抽屉归全局 drawer store 管, 所以"开着"的判据是
    //   drawer store 的 kind —— 这也是 useOfficeFullscreen 的 escapeBlocked
    //   读的那个信号 (两边必须同源, 否则 ESC 归属会错)。
    fireEvent.click(screen.getByTestId('office-desk-it_support'))
    await waitFor(() => {
      expect(useDrawerStore.getState().kind).toBe('employee')
    })
    fireEvent.click(screen.getByTestId('office-immersive-toggle'))
    expect(isImmersive()).toBe(true)

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(
      isImmersive(),
      '抽屉开着时 Esc 被沉浸层抢走了 ⇒ 用户只想关抽屉, 结果界面也退出了',
    ).toBe(true)
  })
})

// ============================================================
// 三、⭐ 系统全屏层
// ============================================================

describe('⭐ 系统全屏层', () => {
  it('环境不支持原生全屏 → **不显示**那个按钮(显示一个必然失败的按钮更差)', async () => {
    await renderOffice()
    expect(screen.queryByTestId('office-native-fullscreen')).toBeFalsy()
  })

  it('支持时按钮出现; 点击 → 对**页面根元素**请求全屏, 且进入沉浸层', async () => {
    setNativeFullscreenEnabled(true)
    // ⚠️ requestFullscreen() 按 API 定义**无参** ⇒ 目标元素只能从 `this` 拿。
    //   (用 vi.fn 记参数会得到 undefined —— 那不是"调用错了"的证据, 是读错了。)
    const targets: Element[] = []
    ;(Element.prototype as any).requestFullscreen = function (this: Element) {
      targets.push(this)
      return Promise.resolve()
    }
    await renderOffice()
    const btn = screen.getByTestId('office-native-fullscreen')
    expect(btn).toBeTruthy()
    fireEvent.click(btn)
    await waitFor(() => {
      expect(targets.length).toBe(1)
    })
    expect(targets[0]).toBe(page())
    await waitFor(() => {
      expect(isImmersive()).toBe(true)
    })
  })

  it('requestFullscreen 被拒 → **说清楚为什么**, 不静默失败', async () => {
    setNativeFullscreenEnabled(true)
    ;(Element.prototype as any).requestFullscreen = vi
      .fn()
      .mockRejectedValue(new Error('not allowed'))
    await renderOffice()
    fireEvent.click(screen.getByTestId('office-native-fullscreen'))
    await waitFor(() => {
      expect(screen.getByText(/系统全屏被拒绝/)).toBeTruthy()
    })
  })

  it('⭐ 状态跟着浏览器走(fullscreenchange), 不自己维护', async () => {
    setNativeFullscreenEnabled(true)
    ;(Element.prototype as any).requestFullscreen = vi.fn().mockResolvedValue(undefined)
    await renderOffice()
    // 浏览器说"进了全屏" ⇒ 按钮文案跟着变
    setFullscreenElement(page())
    document.dispatchEvent(new Event('fullscreenchange'))
    await waitFor(() => {
      expect(screen.getByTestId('office-native-fullscreen').textContent).toContain('退出全屏')
    })
  })

  it('⭐ 从系统全屏退出来 ⇒ **留在沉浸层**(逐层退出, 不是一下全退)', async () => {
    setNativeFullscreenEnabled(true)
    ;(Element.prototype as any).requestFullscreen = vi.fn().mockResolvedValue(undefined)
    await renderOffice()
    fireEvent.click(screen.getByTestId('office-native-fullscreen'))
    await waitFor(() => {
      expect(isImmersive()).toBe(true)
    })
    // 浏览器退出系统全屏(ESC)
    setFullscreenElement(null)
    document.dispatchEvent(new Event('fullscreenchange'))
    await waitFor(() => {
      expect(screen.getByTestId('office-native-fullscreen').textContent).toContain('系统全屏')
    })
    expect(
      isImmersive(),
      '从系统全屏退出来却掉回普通层 ⇒ 用户会以为"系统全屏把界面弄乱了"',
    ).toBe(true)
  })
})

// ============================================================
// 四、⭐ 语义不被"全屏优化"顺手删掉
// ============================================================

describe('⭐ 语义不被全屏优化顺手删掉', () => {
  it('沉浸态下公告板仍在(它是"此刻全局是什么情况"的答案)', async () => {
    await renderOffice()
    fireEvent.click(screen.getByTestId('office-immersive-toggle'))
    expect(screen.getByTestId('office-hud')).toBeTruthy()
  })

  it('⭐ 沉浸态下**降级横幅仍在**(隐掉它 = 把判据不可信说成一切正常)', async () => {
    await renderOffice([emp({ work_state: 'unknown' })], true)
    expect(screen.getByTestId('office-degraded')).toBeTruthy()
    fireEvent.click(screen.getByTestId('office-immersive-toggle'))
    expect(
      screen.getByTestId('office-degraded'),
      '沉浸态把降级横幅隐掉了 ⇒ "状态未知"被静默说成了"一切正常"',
    ).toBeTruthy()
  })
})

// ============================================================
// 五、⭐ 样式层纪律(静态)
// ============================================================

describe('⭐ 沉浸与全屏的样式层纪律', () => {
  it('⭐ 沉浸层与系统全屏层**共用同一套布局规则**(两份必然漂移)', () => {
    // ⚠️ 写成两份(:fullscreen 一套 / 沉浸一套)的症状是:
    //   改了一处忘了另一处 ⇒ 系统全屏里的版式与沉浸里的不一样,
    //   而且**没有任何报错** —— 只能靠肉眼比。
    expect(OFFICE_CSS).toMatch(/\.office-page-immersive,\s*\.office-page:fullscreen\s*\{/)
  })

  it('沉浸态只隐**标题**, 不隐降级横幅与控件', () => {
    expect(OFFICE_CSS).toMatch(
      /\.office-page-immersive \.office-header-titles,\s*\.office-page:fullscreen \.office-header-titles\s*\{\s*display:\s*none;/,
    )
    // ⭐ 沉浸态的任何选择器都**不许**指向降级横幅
    expect(OFFICE_CSS).not.toMatch(/office-page-immersive[^{]*office-degraded-banner/)
  })

  it('⭐ 沉浸的类名不含 `--`(与全站类名纪律一致, 会被 gen-tokens 解析成假 token)', () => {
    const bad = [...OFFICE_CSS.matchAll(/\.(office-[a-z0-9-]*--[a-z0-9-]+)/g)].map((m) => m[1])
    expect(bad, `office.css 出现双横线类名: ${bad.join(' ')}`).toEqual([])
  })

  it('沉浸相关的类都住在 office.css(样式层纪律: 组件里不许堆内联样式)', () => {
    for (const cls of [
      'office-page-immersive',
      'office-header-titles',
      'office-header-right',
      'office-view-controls',
      'office-fullscreen-error',
      'office-hud-item-updated',
      'office-hud-hint',
    ]) {
      expect(OFFICE_CSS, `${cls} 不在 office.css 里`).toContain(cls)
    }
  })
})

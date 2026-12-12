/**
 * ============================================================
 * officeScene.test.tsx — 虚拟办公室「场景化」守卫
 * ============================================================
 *
 * 对应实现:
 *   components/VirtualOffice.tsx / OfficeScene.tsx / OfficeDesk.tsx
 *   components/OfficeRoom.tsx / OfficeDeskArt.tsx / OfficePerson.tsx
 *   assets/office/{room,furniture,people}.tsx
 *   styles/office.css / styles/tokens.css
 *
 * ⭐ 本文件守的是**场景化的语义契约**, 不是"页面能渲染":
 *
 *   1. ⭐ 四态 → 场景载体一一对应:
 *      执行中 = 屏幕代码滚动 / 等审批 = 桌上待批文件 + 琥珀徽标 /
 *      排队 = 号码牌(且**无任何循环动画**) / 空闲 = 杯口热气 /
 *      未知 = **桌面留空** + 灰问号徽标。
 *      ⚠️ "未知"绝不能画成"空闲" —— 那会把一次数据库故障说成
 *      "大家都在休息"(与 app/api/tasks.py::_office_stats 的纪律同源)。
 *   2. ⭐ 等审批计数是**独立**于主状态的一件事, 两件事不互相吞。
 *   3. ⭐ 失败 ≠ 全员空闲。
 *   4. ⭐ 工位顺序 = API 顺序(前端不重排); 空工位**不参与**顺序断言。
 *   5. ⭐ 样式层纪律: 新动效必须有 reduced-motion 降级条目,
 *      旧的卡片动效必须**整体清掉**(不许留下悬空选择器与死 keyframes)。
 *
 * ⚠️ 本文件只 import **已存在**的模块(VirtualOffice / store),
 *   断言全部落在**渲染结果**上 ——
 *   这样"功能还没做"表现为**断言失败**, 而不是收集期的 import 报错。
 *   (收集期报错分不清"守卫跑了"与"守卫没跑起来"。)
 */

import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import VirtualOffice from '../src/components/VirtualOffice'
import { useOfficeStore } from '../src/stores/office'
import { useDrawerStore } from '../src/stores/drawer'
import type { OfficeEmployee } from '../src/api/office'

const SRC = join(__dirname, '..', 'src')
const TOKENS_CSS = readFileSync(join(SRC, 'styles', 'tokens.css'), 'utf8')
const OFFICE_CSS = readFileSync(join(SRC, 'styles', 'office.css'), 'utf8')

/** 场景里的**循环动画载体** —— 排队态要求一个都没有 */
const LOOP_CLASSES = [
  '.office-code-scroll',
  '.office-caret',
  '.office-steam',
  '.office-badge-breathe',
]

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

/** 渲染办公室页并等工位出现(走真实数据通路, 不往 store 里塞状态) */
async function renderOffice(employees: OfficeEmployee[], extra = {}) {
  await mockOverview(employees, extra)
  const utils = render(<VirtualOffice />)
  await waitFor(() => {
    expect(screen.queryAllByTestId(/^office-desk-/).length).toBeGreaterThan(0)
  })
  return utils
}

/** 找到某个工位元素(带 data-work-state 的那个容器) */
function deskOf(container: HTMLElement, employeeId: string): HTMLElement {
  const el = container.querySelector<HTMLElement>(`[data-testid="office-desk-${employeeId}"]`)
  expect(el, `找不到工位 ${employeeId}`).toBeTruthy()
  return el as HTMLElement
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
})

afterEach(() => {
  useOfficeStore.getState().stopPolling()
})

// ============================================================
// 一、场景骨架
// ============================================================

describe('办公室场景骨架', () => {
  it('渲染出场景容器(.office-scene), 而不是卡片栅格(.office-grid)', async () => {
    const { container } = await renderOffice([emp()])
    expect(container.querySelector('.office-scene')).toBeTruthy()
    // ⭐ 旧的卡片栅格必须消失 —— 用户明确"不要现在的卡片样式"
    expect(container.querySelector('.office-grid')).toBeFalsy()
  })

  it('房间环境完整: 墙/窗/门/白板/时钟/绿植/饮水机/地毯都在场', async () => {
    const { container } = await renderOffice([emp()])
    for (const cls of [
      '.office-room',
      '.office-room-wall',
      '.office-room-window',
      '.office-room-door',
      '.office-room-whiteboard',
      '.office-room-clock',
      '.office-room-plant',
      '.office-room-cooler',
      '.office-room-carpet',
    ]) {
      expect(container.querySelector(cls), `房间缺 ${cls}`).toBeTruthy()
    }
  })

  it('工位带名牌(名字 + 岗位两行)', async () => {
    const { container } = await renderOffice([emp({ display_name: '财务专员', title: '报销结算' })])
    const desk = deskOf(container, 'it_support')
    const plate = desk.querySelector('.office-nameplate')
    expect(plate).toBeTruthy()
    expect(plate?.textContent).toContain('财务专员')
    expect(plate?.textContent).toContain('报销结算')
  })
})

// ============================================================
// 二、⭐ 四态 → 场景载体
// ============================================================

describe('⭐ 四态在场景里的载体', () => {
  it('执行中 → 屏幕代码滚动 + 品牌色徽标, 文案「执行中」', async () => {
    const { container } = await renderOffice([emp({ work_state: 'running' })])
    const desk = deskOf(container, 'it_support')
    expect(desk.querySelector('.office-code-scroll')).toBeTruthy()
    expect(desk.querySelector('.office-badge-running')).toBeTruthy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('执行中')
  })

  it('⭐ 等审批 → 桌上待批文件 + 琥珀徽标, 且**不是**代码滚动', async () => {
    const { container } = await renderOffice([emp({ work_state: 'awaiting_approval' })])
    const desk = deskOf(container, 'it_support')
    expect(desk.querySelector('.office-badge-pending')).toBeTruthy()
    expect(desk.querySelector('.office-paper')).toBeTruthy()
    expect(desk.querySelector('.office-code-scroll')).toBeFalsy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('等审批')
  })

  it('排队待跑 → 号码牌 + 灰点徽标, **不得**有任何循环动画', async () => {
    const { container } = await renderOffice([emp({ work_state: 'queued' })])
    const desk = deskOf(container, 'it_support')
    expect(desk.querySelector('.office-badge-queued')).toBeTruthy()
    expect(desk.querySelector('.office-number-card')).toBeTruthy()
    for (const cls of LOOP_CLASSES) {
      expect(desk.querySelector(cls), `排队态不该有 ${cls}`).toBeFalsy()
    }
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('排队待跑')
  })

  it('空闲 → 杯口热气, **无**徽标', async () => {
    const { container } = await renderOffice([emp({ work_state: 'idle' })])
    const desk = deskOf(container, 'it_support')
    expect(desk.querySelector('.office-steam')).toBeTruthy()
    expect(desk.querySelector('.office-badge')).toBeFalsy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('空闲')
  })

  it('⭐ 未知 → **桌面留空** + 灰问号徽标, 绝不显示「空闲」', async () => {
    const { container } = await renderOffice([emp({ work_state: 'unknown' })])
    const desk = deskOf(container, 'it_support')
    // 桌面上不能有任何"在忙"的物件
    for (const cls of [
      '.office-code-scroll',
      '.office-steam',
      '.office-paper',
      '.office-number-card',
      '.office-mug',
    ]) {
      expect(desk.querySelector(cls), `未知态不该有 ${cls}`).toBeFalsy()
    }
    expect(desk.querySelector('.office-badge-unknown')).toBeTruthy()
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('状态未知')
    expect(screen.getByTestId('office-state-it_support').textContent).not.toBe('空闲')
  })

  it('work_state 缺失 → 也按「状态未知」处理(不猜)', async () => {
    await renderOffice([
      emp({ work_state: undefined as unknown as OfficeEmployee['work_state'] }),
    ])
    expect(screen.getByTestId('office-state-it_support').textContent).toBe('状态未知')
  })
})

// ============================================================
// 三、⭐ 等审批计数是独立的一件事
// ============================================================

describe('⭐ 等审批徽标与主状态不互相吞', () => {
  it('主状态执行中 + 存在等审批任务 → 代码滚动**和**便签同时在', async () => {
    const { container } = await renderOffice([
      emp({ work_state: 'running', waiting_approval_count: 1 }),
    ])
    const desk = deskOf(container, 'it_support')
    expect(desk.querySelector('.office-code-scroll')).toBeTruthy()
    expect(screen.getByTestId('office-pending-it_support')).toBeTruthy()
    expect(screen.getByTestId('office-pending-it_support').textContent).toContain('等审批 1')
  })

  it('主状态就是等审批 → **不重复**渲染便签', async () => {
    await renderOffice([emp({ work_state: 'awaiting_approval', waiting_approval_count: 1 })])
    expect(screen.queryByTestId('office-pending-it_support')).toBeFalsy()
  })

  it('没有等审批任务 → 不渲染便签', async () => {
    await renderOffice([emp({ work_state: 'running', waiting_approval_count: 0 })])
    expect(screen.queryByTestId('office-pending-it_support')).toBeFalsy()
  })
})

// ============================================================
// 四、⭐ 失败 ≠ 全员空闲
// ============================================================

describe('⭐ 失败与未知都不是空闲', () => {
  it('概览失败 → 显式错误态, 且**不渲染**任何工位', async () => {
    const api = await import('../src/api/office')
    vi.spyOn(api, 'listOffice').mockRejectedValue(new Error('boom'))
    const { container } = render(<VirtualOffice />)
    await waitFor(() => {
      expect(screen.getByText(/取不到办公室的实时状态/)).toBeTruthy()
    })
    expect(container.querySelectorAll('.office-desk').length).toBe(0)
    expect(screen.queryByTestId('office-desk-it_support')).toBeFalsy()
    // ⭐ 关键断言: 错误文案必须说清"不是大家都没在干活"
    expect(screen.getByText(/这不是"大家都没在干活"/)).toBeTruthy()
  })

  it('degraded → 摆出横幅, 且全员按「状态未知」渲染', async () => {
    const { container } = await renderOffice(
      [emp({ work_state: 'unknown' })],
      { degraded: true },
    )
    expect(screen.getByTestId('office-degraded')).toBeTruthy()
    expect(screen.getByTestId('office-degraded').textContent).toContain('状态未知')
    const states = Array.from(container.querySelectorAll('.office-desk')).map(
      (el) => el.getAttribute('data-work-state'),
    )
    expect(states.every((s) => s === 'unknown')).toBe(true)
  })

  it('健康状态下没有降级横幅', async () => {
    await renderOffice([emp()])
    expect(screen.queryByTestId('office-degraded')).toBeFalsy()
  })
})

// ============================================================
// 五、房间占位与空工位
// ============================================================

describe('房间占位与空工位', () => {
  it('6 人 → 房间 9 个位置(6 占用 + 3 空), 空位**不混入**工位顺序断言', async () => {
    const { container } = await renderOffice([
      emp({ employee_id: 'a_first' }),
      emp({ employee_id: 'b_second' }),
      emp({ employee_id: 'c_third' }),
      emp({ employee_id: 'd_fourth' }),
      emp({ employee_id: 'e_fifth' }),
      emp({ employee_id: 'f_sixth' }),
    ])
    expect(container.querySelectorAll('.office-desk')).toHaveLength(6)
    expect(container.querySelectorAll('.office-desk-empty')).toHaveLength(3)
    // ⭐ 顺序断言只数"有人的工位" —— 空工位的 testid 不带 office-desk- 前缀
    expect(screen.queryAllByTestId(/^office-desk-/)).toHaveLength(6)
    expect(screen.queryAllByTestId(/^office-empty-desk-/)).toHaveLength(3)
  })

  it('空工位不可点击、无人物、无名牌', async () => {
    const { container } = await renderOffice([emp()])
    const empty = container.querySelector('.office-desk-empty')
    expect(empty).toBeTruthy()
    expect(empty?.getAttribute('role')).toBeFalsy()
    expect(empty?.getAttribute('tabindex')).toBeFalsy()
    expect(empty?.querySelector('.office-nameplate')).toBeFalsy()
    expect(empty?.querySelector('.office-person')).toBeFalsy()
  })

  it('⭐ 工位顺序按 API 给的顺序, 前端**不**重排(工位是固定座位)', async () => {
    const { container } = await renderOffice([
      emp({ employee_id: 'sales', display_name: '销售助理' }),
      emp({ employee_id: 'finance', display_name: '财务专员' }),
      emp({ employee_id: 'it_support', display_name: 'IT 服务台' }),
    ])
    const ids = Array.from(container.querySelectorAll('.office-desk')).map((el) =>
      el.getAttribute('data-testid'),
    )
    expect(ids).toEqual(['office-desk-sales', 'office-desk-finance', 'office-desk-it_support'])
  })
})

// ============================================================
// 六、HUD 汇总(公告板条)
// ============================================================

describe('顶部公告板汇总', () => {
  it('四个计数与 API 一致', async () => {
    await renderOffice([
      emp({ employee_id: 'a', work_state: 'running' }),
      emp({ employee_id: 'b', work_state: 'awaiting_approval' }),
      emp({ employee_id: 'c', work_state: 'queued' }),
      emp({ employee_id: 'd', work_state: 'queued' }),
      emp({ employee_id: 'e', work_state: 'idle' }),
      emp({ employee_id: 'f', work_state: 'idle' }),
    ])
    const hud = screen.getByTestId('office-hud')
    expect(hud.textContent).toContain('6 位员工在册')
    expect(hud.textContent).toContain('1 人在执行')
    expect(hud.textContent).toContain('1 人等审批')
    expect(hud.textContent).toContain('2 人排队')
  })
})

// ============================================================
// 七、交互
// ============================================================

describe('工位交互', () => {
  it('点击工位 → 请求打开该员工的抽屉', async () => {
    const { container } = await renderOffice([emp({ employee_id: 'finance' })])
    fireEvent.click(deskOf(container, 'finance'))
    await waitFor(() => {
      // ⭐ 2026-10-29: 抽屉归全局 drawer store 管 (AppDrawer 渲染它)
      const d = useDrawerStore.getState()
      expect(d.kind).toBe('employee')
      expect(d.payload.employeeId).toBe('finance')
    })
  })

  it('⭐ 键盘可达: Enter 与 Space 都能触发', async () => {
    const { container } = await renderOffice([emp({ employee_id: 'ops' })])
    const desk = deskOf(container, 'ops')
    expect(desk.getAttribute('role')).toBe('button')
    expect(desk.getAttribute('tabindex')).toBe('0')
    fireEvent.keyDown(desk, { key: 'Enter' })
    fireEvent.keyDown(desk, { key: ' ' })
    await waitFor(() => {
      const d = useDrawerStore.getState()
      expect(d.kind).toBe('employee')
      expect(d.payload.employeeId).toBe('ops')
    })
  })

  it('悬停工位 → 浮出当前任务标题(在办)', async () => {
    const { container } = await renderOffice([
      emp({
        work_state: 'running',
        current_task: {
          task_id: 't1',
          title: '整理三季度报销单',
          goal: '',
          status: 'RUNNING',
          source: 'demo',
          created_at: '',
          updated_at: '',
        },
      }),
    ])
    const desk = deskOf(container, 'it_support')
    const hover = desk.querySelector('.office-hover-card')
    expect(hover).toBeTruthy()
    expect(hover?.textContent).toContain('整理三季度报销单')
  })
})

// ============================================================
// 八、⭐ 静态: 样式层与动效纪律
// ============================================================

describe('⭐ 样式层与动效纪律', () => {
  it('三个循环动画的 keyframes 都在 tokens.css 里; 退役的徽标呼吸不许回来', () => {
    for (const name of [
      'office-code-scroll',
      'office-caret-blink',
      'office-steam-rise',
    ]) {
      // ⭐ 用**正则**而不是子串: 子串会把 `@keyframes office-code-scroll-x`
      //   也算命中 ⇒ 把 keyframe 改名就绕过了守卫, 守卫等于失明。
      expect(TOKENS_CSS, `tokens.css 缺 @keyframes ${name}`).toMatch(
        new RegExp(`@keyframes\\s+${name}\\s*\\{`),
      )
    }
    // ⭐⭐ 2026-12-13 macOS Vibrancy: 待审批徽标的 opacity 呼吸是纯装饰,
    //   已收敛成静态 (徽标底色/文字已表意)。类名留在 DOM 里,
    //   但动画本体不许被请回来 ⇒ 这条是负向检查, 仍能自证红。
    expect(TOKENS_CSS, 'office-badge-breathe 的循环动画回流了').not.toMatch(
      /@keyframes\s+office-badge-breathe\s*\{/,
    )
  })

  it('⭐ 四个动效类都有 reduced-motion 降级条目 (含已静态化的徽标)', () => {
    // ⭐⭐ 只认 **@media (prefers-reduced-motion) 块里** 的条目。
    //   若只做全文子串查找, 文件主段的 `.office-code-scroll {` 也会命中 ——
    //   那条断言就永远绿, 守卫等于没写(这正是"守卫失明"的典型形态)。
    const blocks = [
      ...TOKENS_CSS.matchAll(/@media\s*\(prefers-reduced-motion[^{]*\{([\s\S]*?)\n\}/g),
    ].map((m) => m[1])
    expect(blocks.length, 'tokens.css 里找不到 prefers-reduced-motion 块').toBeGreaterThan(0)
    for (const cls of [
      '.office-code-scroll',
      '.office-caret',
      '.office-steam',
      '.office-badge-breathe',
    ]) {
      const re = new RegExp(`${cls.replace(/[.]/g, '\\.')}\\s*\\{`)
      expect(
        blocks.some((b) => re.test(b)),
        `reduced-motion 块缺 ${cls}`,
      ).toBe(true)
    }
  })

  it('⭐ 旧的卡片动效**整体清掉**(不留悬空选择器与死 keyframes)', () => {
    for (const dead of [
      '.office-activity-track',
      '.office-activity-scan',
      '.office-activity-dot',
      '@keyframes office-scan',
      '@keyframes office-pending-pulse',
      '.office-desk-pending',
    ]) {
      expect(TOKENS_CSS, `tokens.css 还留着 ${dead}`).not.toContain(dead)
    }
    for (const dead of ['.office-activity-track', '.office-activity-scan', '.office-desk-pending']) {
      expect(OFFICE_CSS, `office.css 还留着 ${dead}`).not.toContain(dead)
    }
  })

  it('office.css 不含裸 hex(色值唯一出处是 tokens.css)', () => {
    const hits = OFFICE_CSS.match(/#[0-9a-fA-F]{3,8}\b/g) ?? []
    expect(hits, `office.css 出现裸 hex: ${hits.join(' ')}`).toEqual([])
  })

  it('⭐ 类名不含 `--`(会被 gen-tokens.mjs 解析成假 token)', () => {
    const bad = [...OFFICE_CSS.matchAll(/\.(office-[a-z0-9-]*--[a-z0-9-]+)/g)].map((m) => m[1])
    expect(bad, `office.css 出现双横线类名: ${bad.join(' ')}`).toEqual([])
  })
})

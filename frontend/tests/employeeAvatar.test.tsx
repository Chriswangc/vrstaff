/**
 * ============================================================
 * 员工头像 (手绘 SVG + identicon 兜底)
 * ============================================================
 *
 * ⭐ 核心不变量: **同一个 employee_id, 任何时候、任何会话都必须长得一样。**
 *   identicon 早期版本用 Math.random(), 于是员工在侧栏和名册卡里
 *   长成两个人 —— 用户以为是两个员工。确定性(FNV-1a)是这里的第一要务。
 */

import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { EmployeeAvatar } from '../src/components/EmployeeAvatar'
import { EMPLOYEE_AVATARS, hasHandDrawnAvatar } from '../src/assets/employees'

/** 与后端 app/domain 的 5 个 EMPLOYEE 声明逐字对齐 */
const KNOWN_EMPLOYEE_IDS = [
  'it_support',
  'hr_assistant',
  'finance',
  'sales',
  'ops',
]

describe('手绘头像注册表', () => {
  it('5 个已注册员工全都有手绘头像', () => {
    for (const id of KNOWN_EMPLOYEE_IDS) {
      expect(hasHandDrawnAvatar(id), `${id} 没有手绘头像`).toBe(true)
    }
  })

  it('未知 id 走 identicon 兜底', () => {
    expect(hasHandDrawnAvatar('not_a_real_employee')).toBe(false)
  })

  it('注册表里没有多余的键(多画一个员工等于多一份要维护的资产)', () => {
    expect(Object.keys(EMPLOYEE_AVATARS).sort()).toEqual([...KNOWN_EMPLOYEE_IDS].sort())
  })
})

describe('EmployeeAvatar 渲染', () => {
  it('手绘头像渲染成带 aria-label 的 svg', () => {
    const { container, getByRole } = render(
      <EmployeeAvatar employeeId="it_support" size={48} title="IT 服务台" />
    )
    const img = getByRole('img')
    expect(img.getAttribute('aria-label')).toBe('IT 服务台')
    expect(container.querySelector('svg')).toBeTruthy()
  })

  it('尺寸生效(名册卡 48 / 侧栏 22 / 工作台 64)', () => {
    for (const size of [22, 40, 48, 64]) {
      const { container, unmount } = render(<EmployeeAvatar employeeId="ops" size={size} />)
      const svg = container.querySelector('svg')!
      expect(svg.getAttribute('width')).toBe(String(size))
      expect(svg.getAttribute('height')).toBe(String(size))
      unmount()
    }
  })

  it('忙碌时带状态灯, 空闲时不带', () => {
    const busy = render(<EmployeeAvatar employeeId="ops" size={40} status="busy" />)
    expect(busy.container.querySelector('.status-ring-live')).toBeTruthy()
    busy.unmount()

    const idle = render(<EmployeeAvatar employeeId="ops" size={40} status="idle" />)
    // 空闲只有灰点, **不得**有辉光 —— 辉光是状态编码, 空闲不是"状态亮起"
    expect(idle.container.querySelector('.status-ring-live')).toBeFalsy()
    idle.unmount()
  })

  it('不传 status 时完全不渲染状态灯(不猜)', () => {
    const { container } = render(<EmployeeAvatar employeeId="sales" size={40} />)
    expect(container.querySelector('.status-ring-live')).toBeFalsy()
    expect(container.querySelector('[aria-hidden="true"]')).toBeFalsy()
  })
})

describe('identicon 兜底的确定性', () => {
  it('⭐ 同一个 id 两次渲染的图形完全一致', () => {
    const first = render(<EmployeeAvatar employeeId="brand_new_hire" size={48} />)
    const a = first.container.querySelector('svg')!.innerHTML
    first.unmount()

    const second = render(<EmployeeAvatar employeeId="brand_new_hire" size={48} />)
    const b = second.container.querySelector('svg')!.innerHTML
    second.unmount()

    expect(a).toBe(b)
  })

  it('不同 id 产出不同图形(否则所有新员工长得一样)', () => {
    const sig = (id: string) => {
      const { container, unmount } = render(<EmployeeAvatar employeeId={id} size={48} />)
      const s = container.querySelector('svg')!.innerHTML
      unmount()
      return s
    }
    expect(sig('alice')).not.toBe(sig('bob'))
    expect(sig('alice')).not.toBe(sig('carol'))
  })

  it('identicon 同样带 aria-label(无障碍不因走兜底而降级)', () => {
    const { getByRole } = render(<EmployeeAvatar employeeId="brand_new_hire" title="新同事" />)
    expect(getByRole('img').getAttribute('aria-label')).toBe('新同事')
  })

  it('兜底路径不会渲染手绘图形(5×5 网格而非外框+记号)', () => {
    const { container } = render(<EmployeeAvatar employeeId="unknown_person" size={48} />)
    const rects = container.querySelectorAll('svg rect')
    // 5×5 网格 = 25 格, 加上 1 个底板 rect
    expect(rects.length).toBeGreaterThan(1)
    expect(rects.length).toBeLessThanOrEqual(26)
  })

  // ================================================================
  // ⭐ 兜底头像与手绘头像必须"像一家人" (2026-10-21 浅色迁移时补)
  // ================================================================
  //
  // 背景: 旧版兜底头像是"直角白方块 + 灰格铺满整块"。实测截图里,
  //   名册卡阵中"深度研究员"(无手绘头像, 走兜底)显示成一个**大号马赛克方块**,
  //   而旁边 5 个手绘头像都是小巧的圆角人像 —— 一眼就像"图片加载坏了",
  //   而不是"一个员工"。于是"占位图反模式"其实是**已经在产品里发生了**。
  //
  // 这两条断言把"同底板 + 图案留白"钉死: 下一个人想改兜底头像的视觉,
  // 必须先决定要不要改这条规则, 而不是顺手改掉。

  it('⭐ 兜底头像与手绘头像共用同一块底板(几何/填充/描边逐项一致)', () => {
    const hand = render(<EmployeeAvatar employeeId="it_support" size={48} />)
    const handTile = hand.container.querySelector('svg rect')!
    hand.unmount()

    const fallback = render(<EmployeeAvatar employeeId="unknown_person" size={48} />)
    const fallbackTile = fallback.container.querySelector('svg rect')!

    for (const attr of ['x', 'y', 'width', 'height', 'rx', 'fill', 'stroke', 'stroke-width']) {
      expect(fallbackTile.getAttribute(attr), `底板属性 ${attr} 与手绘头像不一致`).toBe(
        handTile.getAttribute(attr),
      )
    }
  })

  it('⭐ 兜底图案居中留白, 不铺满底板(铺满 = 像坏图而不是像头像)', () => {
    const { container } = render(<EmployeeAvatar employeeId="unknown_person" size={48} />)
    const all = [...container.querySelectorAll('svg rect')]
    const tile = all[0]
    const cells = all.slice(1)
    expect(cells.length).toBeGreaterThan(0)

    const tileX = Number(tile.getAttribute('x'))
    const tileRight = tileX + Number(tile.getAttribute('width'))
    for (const c of cells) {
      const x = Number(c.getAttribute('x'))
      const right = x + Number(c.getAttribute('width'))
      expect(x, '图案贴到左边框了 —— 没有留白就不是头像, 是色块').toBeGreaterThan(tileX)
      expect(right, '图案贴到右边框了 —— 没有留白就不是头像, 是色块').toBeLessThan(tileRight)
    }
  })
})

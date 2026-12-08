/**
 * ============================================================
 * 员工头像（确定性 identicon —— 唯一一条路）
 * ============================================================
 *
 * ⭐ 口径变更（2026-12-07 切片 2 · 2e）:
 *   旧版有一份**按 employee_id 写死**的手绘 SVG 注册表（5 张头像），
 *   测试因此断言「5 个已注册员工全都有手绘头像」。切片 2 删掉了
 *   「写死的员工美术资产」⇒ 前端不再持有任何岗位专属美术 ⇒
 *   这份注册表连同它的断言一起退场。
 *
 * ⭐ 为什么这不是「退化」而是「对齐」:
 *   写死注册表 = 把「本产品有哪些岗位」写进前端产品代码，
 *   换个垂类就得改前端 —— 与后端那 599 行 Python 领域画像是同一种病。
 *   规约把「写死的员工美术资产」列进切片 2 的删除清单。
 *
 * ⭐ 核心不变量仍然只有一条: **同一个 employee_id,
 *   任何时候、任何会话都必须长得一样。**
 *   identicon 早期版本用 Math.random()，于是员工在侧栏和名册卡里
 *   长成两个人 —— 用户以为是两个员工。确定性（FNV-1a）是第一要务。
 *
 * ⭐ 每条用例都必须有**一条专属变异**（覆盖矩阵的一对一）:
 *   ⇒ 本文件的 13 条用例与变异注册表里的 13 条「员工头像守卫」一一对应；
 *   ⇒ 变异跑完必须**打红本文件**（实测记录见 8E 实测制品）。
 */

import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { EmployeeAvatar } from '../src/components/EmployeeAvatar'

/**
 * 前端源码目录（用于「零手绘资产」这条结构性断言）。
 * 之所以用扫描源码而不是只断言「组件导出」：
 *   删掉注册表还不够 —— 任何人把写死的 SVG 再写回来也算回归。
 */
const SRC_DIR = join(__dirname, '..', 'src')

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      walk(full, out)
    } else if (/\.(ts|tsx|css)$/.test(full)) {
      out.push(full)
    }
  }
  return out
}

describe('⭐ 前端不持有岗位专属美术资产（切片 2 · 2e）', () => {
  it('源码里不再有手绘头像注册表', () => {
    const offenders = walk(SRC_DIR).filter((f) => {
      const text = readFileSync(f, 'utf8')
      return (
        text.includes('EMPLOYEE_AVATARS') ||
        text.includes('hasHandDrawnAvatar') ||
        text.includes('src/assets/employees')
      )
    })
    expect(offenders).toEqual([])
  })

  it('办公室场景不再有按 employee_id 写死的坐姿像注册表', () => {
    const offenders = walk(SRC_DIR).filter((f) => {
      const text = readFileSync(f, 'utf8')
      return text.includes('OFFICE_PEOPLE') || text.includes('officePersonArt')
    })
    expect(offenders).toEqual([])
  })

  it('tokens.css 里不再声明按岗位分叉的颜色', () => {
    const css = readFileSync(join(SRC_DIR, 'styles', 'tokens.css'), 'utf8')
    expect(css).not.toMatch(/--emp-[a-z-]+:/)
  })
})

describe('EmployeeAvatar 渲染', () => {
  it('渲染成带 aria-label 的 svg', () => {
    const { container, getByRole } = render(
      <EmployeeAvatar employeeId="it_support" size={48} title="IT 服务台" />
    )
    const img = getByRole('img')
    expect(img.getAttribute('aria-label')).toBe('IT 服务台')
    expect(container.querySelector('svg')).toBeTruthy()
  })

  it('无 title 时 aria-label 回落成 employee_id', () => {
    // 无障碍名**不许消失**：没有 title 时用 employee_id 兜底，
    // 屏读器至少还能念出"这是谁"，而不是一个空标签。
    const { getByRole } = render(<EmployeeAvatar employeeId="brand_new_hire" size={48} />)
    expect(getByRole('img').getAttribute('aria-label')).toBe('brand_new_hire')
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

describe('identicon 的确定性与网格', () => {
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

  it('identicon 是 5×5 网格(格子数 ≤ 25 + 1 底板)', () => {
    // ⭐ 5×5 = 最多 25 格 + 1 块底板 rect ⇒ 矩形总数落在 (1, 26]。
    //   超出这个上限 = 网格被改坏了（曾经有人在每行后面追加了一份）。
    for (const id of ['it_support', 'hr_assistant', 'unknown_person', 'brand_new_hire']) {
      const { container, unmount } = render(<EmployeeAvatar employeeId={id} size={48} />)
      const rects = container.querySelectorAll('svg rect')
      expect(rects.length, `${id} 的 rect 数异常`).toBeGreaterThan(1)
      expect(rects.length, `${id} 的 rect 数异常`).toBeLessThanOrEqual(26)
      unmount()
    }
  })
})

describe('底板几何与留白', () => {
  it('⭐ 底板几何固定(48×48 坐标系, 尺寸只整体缩放)', () => {
    // ⭐ 底板画在 48×48 的 viewBox 里, 尺寸只做整体缩放 ⇒
    //   **无论头像多大**, 底板自身的几何必须逐项一致。
    //   (旧版这条是「兜底 vs 手绘」的对比; 现在没有手绘可比 ——
    //    改成「底板几何是常数」, 性质不变: 头像不能各画各的。)
    const expected = { x: '1.5', y: '1.5', width: '45', height: '45', rx: '11' }
    for (const size of [22, 48, 64]) {
      const { container, unmount } = render(<EmployeeAvatar employeeId="it_support" size={size} />)
      const tile = container.querySelector('svg rect')!
      for (const [attr, value] of Object.entries(expected)) {
        expect(tile.getAttribute(attr), `size=${size} 的底板 ${attr} 不是常数`).toBe(value)
      }
      unmount()
    }
  })

  it('⭐ 图案居中留白, 不铺满底板(铺满 = 像坏图而不是像头像)', () => {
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

/**
 * ============================================================
 * OfficeScene.tsx — 虚拟办公室的整间场景
 * ============================================================
 *
 * ⭐ 房间是 3 列 × 3 排 = **9 个工位**。
 *   为什么是 9 而不是"有多少人摆多少": 房间的**形状**是这页的构图骨架 ——
 *   它让人一眼看出"这是一间办公室, 现在坐着 6 个人, 还有 3 个位置空着"。
 *   空位置本身也是信息(编制没满), 所以它们必须占位, 只是不画人。
 *
 * ⭐ 座位从**靠墙的一排**开始按 API 顺序落座, 空位留在最靠近观众的一排。
 *   两个理由:
 *   1. 视觉顺序(从上到下)与 API 顺序**一致** —— 画面从上往下扫一遍,
 *      看到的顺序与名册/抽屉里的名单顺序相同。
 *   2. 空位在画面**下缘**(离观众最近的一排), 也就是首屏之外的地方 ——
 *      而首屏必须留给 6 个正在干活的人。空位是次要信息, 该往后放。
 *
 * ⭐ ⭐ 工位顺序 = API 给的顺序, 前端**不**重排:
 *   工位是**固定座位** —— 人不该因为忙就换位置, 位置跳变会让
 *   "盯着某个人看"这件事失效(与名册、抽屉里的名单顺序同一条纪律)。
 *   后端已经按 employee_id 字典序返回, 这里原样落座。
 *
 * ⭐ 透视(2.5D)只靠两件事表达, 不做真 3D:
 *   1. 房间本身: 墙/地/地毯是斜的
 *   2. 越靠后排的工位**越小**(scale .88 / .94 / 1)
 *   假 3D 的成本在交互与可访问性上, 收益只有一点点 —— 不划算。
 * ============================================================
 */

import OfficeRoom from './OfficeRoom'
import OfficeDesk, { OfficeEmptyDesk } from './OfficeDesk'
import type { ReactElement } from 'react'
import type { OfficeEmployee } from '../api/office'

interface OfficeSceneProps {
  employees: OfficeEmployee[]
  onOpen: (employeeId: string) => void
}

/** 每排几个工位 */
const COLS = 3
/** 房间总共几排 */
const ROWS = 3
/** 房间总工位数 */
export const OFFICE_SLOTS = COLS * ROWS

/**
 * ⭐ 排的修饰类。**DOM 顺序 = 视觉顺序 = 从上到下**:
 *   far(靠墙, 最远, 最小) → mid → near(离观众最近, 最大)。
 *   员工按 API 顺序依次落座, 所以第一排坐的是名单里的前三位。
 */
export const OFFICE_ROW_MODIFIERS = ['far', 'mid', 'near'] as const

export default function OfficeScene({ employees, onOpen }: OfficeSceneProps) {
  const cells: ReactElement[] = []
  for (let i = 0; i < OFFICE_SLOTS; i += 1) {
    const employee = employees[i]
    cells.push(
      employee ? (
        <OfficeDesk key={employee.employee_id} employee={employee} onOpen={onOpen} />
      ) : (
        <OfficeEmptyDesk key={`empty-${i}`} index={i} />
      ),
    )
  }

  return (
    <div className="office-scene">
      <OfficeRoom>
        <div className="office-desks">
          {OFFICE_ROW_MODIFIERS.map((modifier, rowIndex) => (
            <div key={modifier} className={`office-desk-row office-desk-row-${modifier}`}>
              {cells.slice(rowIndex * COLS, (rowIndex + 1) * COLS)}
            </div>
          ))}
        </div>
      </OfficeRoom>
    </div>
  )
}

/**
 * ============================================================
 * OfficePerson.tsx — 场景里的一个员工(坐姿半身像)
 * ============================================================
 *
 * ⭐ 为什么拆成"身体"与"前臂"两层:
 *   桌子要盖住人的下半身(人才像"坐在桌后面"),
 *   而手要搭在桌面上(手才像"在用这台电脑")。
 *   两个相反的遮挡要求 ⇒ 身体画在桌**前**, 前臂画在桌**后**。
 *   所以这里不是一个组件, 而是同一副骨架的两个片段。
 *
 * ⚠️ 兜底: employee_id 未登记时用「通用同事」(同骨架 + 中性冷灰),
 *   绝不退化成 identicon 马赛克方块 —— 那读起来像图片加载坏了,
 *   而不是"这里坐着一位同事"。
 * ============================================================
 */

import { officePersonArt } from '../assets/office/people'

interface OfficePersonProps {
  employeeId: string
  /** back = 画在桌子后面(身体); front = 画在桌子上面(前臂) */
  layer: 'back' | 'front'
}

export default function OfficePerson({ employeeId, layer }: OfficePersonProps) {
  const art = officePersonArt(employeeId)
  return (
    <g className={layer === 'back' ? 'office-person' : 'office-person-arms'}>
      {layer === 'back' ? art.body : art.arms}
    </g>
  )
}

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
 * ⭐ 为什么**所有人共用一位**「通用同事」(2026-12-07 切片 2 · 2e):
 *   旧形态有 6 位按 employee_id 写死的坐姿像 ⇒ 前端产品代码里
 *   存着一份「本产品有哪些岗位」的名单（换垂类就得改前端）。
 *   规约把「写死的员工美术资产」列进切片 2 的删除清单 ⇒ 现在
 *   场景里所有人都是同一位中性冷灰的同事，身份由**工位名牌**承担。
 *
 * ⚠️ 兜底: 绝不能退化成 identicon 马赛克方块 —— 那读起来像图片加载坏了,
 *   而不是"这里坐着一位同事"。
 * ============================================================
 */

import { OFFICE_PERSON_ART } from '../assets/office/people'

interface OfficePersonProps {
  /** back = 画在桌子后面(身体); front = 画在桌面上方(前臂) */
  layer: 'back' | 'front'
}

export default function OfficePerson({ layer }: OfficePersonProps) {
  const art = OFFICE_PERSON_ART
  return (
    <g className={layer === 'back' ? 'office-person' : 'office-person-arms'}>
      {layer === 'back' ? art.body : art.arms}
    </g>
  )
}

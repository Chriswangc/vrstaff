/**
 * ============================================================
 * assets/office/people.tsx — 办公室里的「通用同事」
 * ============================================================
 *
 * ⭐ 为什么只剩一位（2026-12-07 切片 2 · 2e：删除「写死的员工美术资产」）:
 *   旧形态有 6 位**按 employee_id 写死**的坐姿像（it_support / hr_assistant /
 *   finance / sales / ops / researcher）—— 那是把「本产品有哪些岗位」
 *   写进了前端产品代码 ⇒ 换一个垂类就得改前端（与后端那 599 行 Python
 *   领域画像同一种病，只是换了个地方住）。
 *   规约把「写死的员工美术资产」列进**切片 2 的删除清单**，同时把
 *   「领域包自定义头像与美术资产」列为**不在范围内** ⇒
 *   两句合起来就是终态：**前端不持有任何岗位专属美术**。
 *
 * ⭐ 那办公室里的人还画不画?
 *   画 —— 但**所有人都是同一位「通用同事」**（中性冷灰）。
 *   刻意不借用任何岗位色：借用会凭空造出一个不存在的身份。
 *   身份信息由**工位名牌**（display_name）承担，不靠长相区分。
 *
 * ⚠️ 为什么绝不能退化成 identicon 马赛克方块:
 *   那读起来像「图片加载坏了」，而不是「这里坐着一位同事」。
 *   ⇒ 场景里的人必须是**一个人形**，只是所有人共用一个。
 *
 * ⚠️ 色值一律 var() 引用 tokens.css —— themeTokens.test.ts 禁止组件裸 hex。
 * ============================================================
 */

import type { ReactElement } from 'react'

/** 一名办公室员工的坐姿像零件 */
export interface OfficePersonArt {
  /** 身体(头/发/躯干) —— 画在桌子**后面** */
  body: ReactElement
  /** 前臂搭在桌面上 —— 画在桌子**上面** */
  arms: ReactElement
}

/** 画一个人需要的全部参数 */
interface FigureSpec {
  skin: string
  cloth: string
  /** 头发(或帽子) —— 盖在头皮上 */
  hair: ReactElement
}

/** 肤色 */
const SKIN_FAIR = 'var(--avatar-skin-fair)'

/**
 * ⭐ 共用骨架。
 *
 * 坐标系 = 桌面坐标系(240×230): 头心 (120, 74), 桌面顶边 y=120。
 * 躯干画到 y=142 —— 比桌面顶边低 22, 于是桌面会盖住下半身,
 * 人看起来就是"坐在桌子后面", 而不是"站在桌子前面"。
 */
function buildFigure(spec: FigureSpec): OfficePersonArt {
  const body = (
    <g>
      {/* 颈 (上端被头遮住, 下端被肩遮住) */}
      <path d="M113 86 H127 V101 A7 7 0 0 1 113 101 Z" fill={spec.skin} />
      {/* 肩身 */}
      <path d="M86 142 C86 112 101 97 120 97 C139 97 154 112 154 142 Z" fill={spec.cloth} />
      {/* 耳 */}
      <circle cx="99" cy="76" r="3.4" fill={spec.skin} />
      <circle cx="141" cy="76" r="3.4" fill={spec.skin} />
      {/* 头 */}
      <circle cx="120" cy="74" r="19" fill={spec.skin} />
      {spec.hair}
      {/* 五官: 眼 + 嘴(弧线, 表情来源) */}
      <circle cx="112" cy="73" r="1.9" fill="var(--avatar-ink)" />
      <circle cx="128" cy="73" r="1.9" fill="var(--avatar-ink)" />
      <path
        d="M113 83 Q120 87 127 83"
        fill="none"
        stroke="var(--avatar-ink)"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </g>
  )

  const arms = (
    <g>
      {/* 左臂 → 伸向键盘 */}
      <path
        d="M100 112 C93 124 87 133 83 140"
        fill="none"
        stroke={spec.cloth}
        strokeWidth="12"
        strokeLinecap="round"
      />
      <circle cx="82" cy="141" r="5.2" fill={spec.skin} />
      {/* 右臂 → 落在键盘另一端 */}
      <path
        d="M140 112 C146 124 149 133 150 140"
        fill="none"
        stroke={spec.cloth}
        strokeWidth="12"
        strokeLinecap="round"
      />
      <circle cx="151" cy="141" r="5.2" fill={spec.skin} />
    </g>
  )

  return { body, arms }
}

/**
 * ⭐ 通用同事 —— 办公室里所有工位共用这一位。
 * 刻意用**中性冷灰**: 借用岗位色会凭空造出一个不存在的身份。
 */
const FALLBACK = buildFigure({
  skin: SKIN_FAIR,
  cloth: 'var(--office-person-fallback-cloth)',
  hair: (
    <path
      d="M101 70 C101 55 109 48 120 48 C131 48 139 55 139 70 C134 64 129 61 120 61 C111 61 106 64 101 70 Z"
      fill="var(--avatar-hair-brown)"
    />
  ),
})

/** 办公室里的通用同事（**没有**按 employee_id 的注册表 —— 见文件头） */
export const OFFICE_PERSON_ART: OfficePersonArt = FALLBACK

/**
 * ============================================================
 * 虚拟员工头像 (拟人化插画 · 5 张同构 SVG)
 * ============================================================
 *
 * ⚠️ 为什么是内联 JSX 而不是 `.svg` 文件:
 *   头像要跟暗色主题走(底板/描边读 CSS 变量), `<img src="x.svg">` 是
 *   独立文档, 既不继承主题也不能被 CSS 选中 —— 内联是唯一干净路径。
 *
 * 拟人化设计规格 (2026-10 样式重构, 取代旧的单色"岗位记号"头像):
 *   - 48×48 viewBox, 五张共用同一副骨架(底板/颈/肩/头坐标一致),
 *     差异只在发型/头饰/服装/岗位色 —— 成组时的秩序感来源;
 *   - 侧栏 22px 下仍可辨认: 只用大色块与粗轮廓, 不画 1px 细节;
 *   - 扁平 2D 矢量: 禁止渐变 / 发光 / 外阴影 / emoji / 塑料 3D;
 *   - ⚠️ 色值**必须**走 var() 引用 tokens.css 的「员工拟人头像色板」,
 *     darkOnlyTokens.test.ts 禁止组件裸 hex。岗位色刻意与状态色
 *     (success/warning/danger)错开色相, 身份色不得被误读成状态。
 *
 * 岗位特征速查:
 *   it_support   头戴式耳麦(品牌蓝) + 短碎发 + 拉链工装   —— 技术支持
 *   hr_assistant 侧垂波波头 + 圆领衫 + 玫瑰领线          —— 人事助理
 *   finance      方框眼镜 + 侧分背头 + 衬衫领带(金铜)     —— 财务结算
 *   sales        上扬刘海 + 挑眉 + V 领开衫(赭石)         —— 销售顾问
 *   ops          毛线帽 + 连帽衫抽绳(青灰)                —— 运营值守
 *
 * 键 = employee_id (与后端 EmployeeSpec.employee_id 逐字对应,
 * 见 app/domain/employees.py 与各 profile 的 EMPLOYEE 声明)。
 */

import type { ReactElement } from 'react'

/** 共用底板: 圆角方 tile, 亮暗随主题 */
const TILE = (
  <rect
    x="1.5"
    y="1.5"
    width="45"
    height="45"
    rx="11"
    fill="var(--bg-active)"
    stroke="var(--border-default)"
    strokeWidth="1"
  />
)

/** 共用骨架: 颈 → 肩身 → 头 (JSX 内的先后顺序即遮挡关系) */
function Bust({ skin, cloth }: { skin: string; cloth: string }) {
  return (
    <>
      {/* 颈 (上端被头遮住, 下端被肩身遮住) */}
      <path d="M21 25.5 H27 V31 A3 3 0 0 1 21 31 Z" fill={skin} />
      {/* 肩身 */}
      <path
        d="M9.5 46.5 C9.5 37.5 15.5 32.5 24 32.5 C32.5 32.5 38.5 37.5 38.5 46.5 Z"
        fill={cloth}
      />
      {/* 头 */}
      <circle cx="24" cy="19" r="8.75" fill={skin} />
    </>
  )
}

/** 共用五官: 眼睛 (半径各岗位微调) */
function Eyes({ r = 1.25 }: { r?: number }) {
  return (
    <>
      <circle cx="20.6" cy="19.1" r={r} fill="var(--avatar-ink)" />
      <circle cx="27.4" cy="19.1" r={r} fill="var(--avatar-ink)" />
    </>
  )
}

/** 共用五官: 嘴型 (弧线各岗位不同, 表情来源) */
function Mouth({ d, w = 1.1 }: { d: string; w?: number }) {
  return (
    <path
      d={d}
      fill="none"
      stroke="var(--avatar-ink)"
      strokeWidth={w}
      strokeLinecap="round"
    />
  )
}

export const EMPLOYEE_AVATARS: Record<string, ReactElement> = {
  // IT 服务台 —— 头戴耳麦 + 短碎发 + 拉链工装: 系统排障
  it_support: (
    <>
      {TILE}
      <Bust skin="var(--avatar-skin-warm)" cloth="var(--emp-it-support-cloth)" />
      {/* 耳 (耳麦压在上面) */}
      <circle cx="15.4" cy="19.6" r="1.5" fill="var(--avatar-skin-warm)" />
      <circle cx="32.6" cy="19.6" r="1.5" fill="var(--avatar-skin-warm)" />
      {/* 短碎发: 帽形 + 锯齿发际 */}
      <path
        d="M15.25 18.5 C15.25 11.5 18.8 9.2 24 9.2 C29.2 9.2 32.75 11.5 32.75 18.5 L30.9 14.9 L28.3 16.7 L25.5 14.3 L22.2 16.9 L19.3 14.5 L17.1 16 Z"
        fill="var(--avatar-hair-black)"
      />
      {/* 头戴耳麦 (岗位色 = 品牌蓝) */}
      <path
        d="M14.6 17.6 C14.6 10.4 18.6 7.4 24 7.4 C29.4 7.4 33.4 10.4 33.4 17.6"
        fill="none"
        stroke="var(--brand)"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <rect x="12.4" y="15.9" width="4.2" height="6.6" rx="2" fill="var(--brand)" />
      <rect x="31.4" y="15.9" width="4.2" height="6.6" rx="2" fill="var(--brand)" />
      <path
        d="M33.6 22.6 C32.8 24.7 30.6 25.8 28.3 25.5"
        fill="none"
        stroke="var(--brand)"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
      <circle cx="27.7" cy="25.6" r="1.1" fill="var(--brand)" />
      <Eyes />
      <Mouth d="M22.2 23.2 Q24 24.6 25.8 23.2" />
      {/* 工装领口 + 拉链 */}
      <path d="M20.6 32.9 L24 35.7 L27.4 32.9" fill="none" stroke="var(--emp-it-support-deep)" strokeWidth="1.2" strokeLinecap="round" />
      <path d="M24 35.7 V46.5" stroke="var(--emp-it-support-deep)" strokeWidth="1.4" strokeLinecap="round" />
    </>
  ),

  // HR 助理 —— 侧垂波波头 + 圆领衫 + 玫瑰领线: 人事流程
  hr_assistant: (
    <>
      {TILE}
      {/* 脑后发量 (比头大一圈, 露出头周光环) */}
      <circle cx="24" cy="19.4" r="10.3" fill="var(--avatar-hair-brown)" />
      <Bust skin="var(--avatar-skin-fair)" cloth="var(--emp-hr_assistant-cloth)" />
      {/* 齐刘海 (波浪下缘) */}
      <path
        d="M15.4 18.4 C15.4 12.2 18.9 10 24 10 C29.1 10 32.6 12.2 32.6 18.4 C32.6 16.1 30.6 14.8 28.4 15.2 C26.5 15.6 25.5 15.3 24 15.3 C22.5 15.3 21.5 15.6 19.6 15.2 C17.4 14.8 15.4 16.1 15.4 18.4 Z"
        fill="var(--avatar-hair-brown)"
      />
      {/* 两侧发垂 (搭在肩前) */}
      <path
        d="M14.9 16.8 C13.9 20 14 23.2 15.3 25.3 C16.2 26.8 18.2 26.4 18.4 24.6 L18.9 17.6 Z"
        fill="var(--avatar-hair-brown)"
      />
      <path
        d="M33.1 16.8 C34.1 20 34 23.2 32.7 25.3 C31.8 26.8 29.8 26.4 29.6 24.6 L29.1 17.6 Z"
        fill="var(--avatar-hair-brown)"
      />
      <Eyes />
      <Mouth d="M21.8 22.9 Q24 24.9 26.2 22.9" w={1.2} />
      {/* 玫瑰领线 */}
      <path
        d="M19.9 33.4 C21.5 35.8 26.5 35.8 28.1 33.4"
        fill="none"
        stroke="var(--emp-hr_assistant-accent)"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </>
  ),

  // 财务专员 —— 方框眼镜 + 侧分背头 + 衬衫领带(金铜): 报销结算
  finance: (
    <>
      {TILE}
      <Bust skin="var(--avatar-skin-warm)" cloth="var(--emp-finance-cloth)" />
      <circle cx="15.4" cy="19.6" r="1.5" fill="var(--avatar-skin-warm)" />
      <circle cx="32.6" cy="19.6" r="1.5" fill="var(--avatar-skin-warm)" />
      {/* 侧分背头: 发际线右高左低 */}
      <path
        d="M15.25 18.6 C15.25 11.6 18.8 9.3 24 9.3 C29.2 9.3 32.75 11.6 32.75 18.6 C32.75 16.3 31.2 14.8 28.9 14.5 C27.2 14.3 25.6 14.2 24 14.2 C21.6 14.2 18.9 14.6 16.8 15.9 C16 16.4 15.25 17.2 15.25 18.6 Z"
        fill="var(--avatar-hair-black)"
      />
      <Eyes r={1.1} />
      <Mouth d="M22.4 23.4 Q24 24.4 25.6 23.4" />
      {/* 方框眼镜 (压在眼睛上) */}
      <rect x="16.4" y="16.9" width="5.8" height="4.7" rx="1.3" fill="none" stroke="var(--avatar-ink)" strokeWidth="1.1" />
      <rect x="25.8" y="16.9" width="5.8" height="4.7" rx="1.3" fill="none" stroke="var(--avatar-ink)" strokeWidth="1.1" />
      <path d="M22.2 19 H25.8 M16.4 18.6 H15.3 M31.6 18.6 H32.7" stroke="var(--avatar-ink)" strokeWidth="1.1" strokeLinecap="round" />
      {/* 衬衫领 + 金铜领带 */}
      <path d="M20.4 32.9 L24 36.3 L27.6 32.9" fill="none" stroke="var(--avatar-light)" strokeWidth="1.2" strokeLinecap="round" />
      <rect x="22.9" y="34.1" width="2.2" height="2.4" rx="0.7" fill="var(--emp-finance-accent)" />
      <path d="M24 36.5 L26.1 39 L24 44.4 L21.9 39 Z" fill="var(--emp-finance-accent)" />
    </>
  ),

  // 销售顾问 —— 上扬刘海 + 挑眉 + V 领开衫(赭石): 客户拓展
  sales: (
    <>
      {TILE}
      <Bust skin="var(--avatar-skin-warm)" cloth="var(--emp-sales-cloth)" />
      <circle cx="15.4" cy="19.6" r="1.5" fill="var(--avatar-skin-warm)" />
      <circle cx="32.6" cy="19.6" r="1.5" fill="var(--avatar-skin-warm)" />
      {/* 栗色刘海 + 额前发卷 */}
      <path
        d="M15.25 18.4 C15.25 11.6 18.8 9.4 24 9.4 C29.2 9.4 32.75 11.6 32.75 18.4 C32.75 16.2 31.1 14.9 29 15.3 C27 15.7 25.8 15.3 24 15.3 C22.2 15.3 21 15.7 19 15.3 C16.9 14.9 15.25 16.2 15.25 18.4 Z"
        fill="var(--avatar-hair-chestnut)"
      />
      <path
        d="M22.3 10.2 C21 7.2 24.8 5.4 27.4 6.9 C25.9 7.3 25.1 8.5 25.4 10.4 Z"
        fill="var(--avatar-hair-chestnut)"
      />
      <Eyes />
      {/* 挑眉: 生意人的表情 */}
      <path d="M19.4 16.6 L21.9 16.1 M26.1 16.1 L28.6 16.6" stroke="var(--avatar-ink)" strokeWidth="1.1" strokeLinecap="round" />
      <Mouth d="M21.4 22.6 Q24 25.6 26.6 22.6" w={1.3} />
      {/* V 领开衫 (赭石滚边) */}
      <path d="M20.9 32.9 L24 36.7 L27.1 32.9" fill="none" stroke="var(--emp-sales-accent)" strokeWidth="1.3" strokeLinecap="round" />
    </>
  ),

  // 运营专员 —— 毛线帽 + 连帽衫抽绳(青灰): 值守轮班
  ops: (
    <>
      {TILE}
      <Bust skin="var(--avatar-skin-deep)" cloth="var(--emp-ops-cloth)" />
      <circle cx="15.4" cy="19.6" r="1.5" fill="var(--avatar-skin-deep)" />
      <circle cx="32.6" cy="19.6" r="1.5" fill="var(--avatar-skin-deep)" />
      {/* 毛线帽: 帽体 + 翻边 + 帽顶绒球 */}
      <path
        d="M15.25 18.4 C15.25 10.9 18.8 8.5 24 8.5 C29.2 8.5 32.75 10.9 32.75 18.4 Z"
        fill="var(--emp-ops-deep)"
      />
      <rect x="14.6" y="15.7" width="18.8" height="4.2" rx="2.1" fill="var(--emp-ops-accent)" />
      <circle cx="24" cy="7.9" r="1.7" fill="var(--emp-ops-accent)" />
      <Eyes r={1.2} />
      <Mouth d="M22.5 23.5 Q24 24.3 25.5 23.5" />
      {/* 连帽衫: 领口 + 抽绳 */}
      <path
        d="M20.7 32.8 C22.1 34.7 25.9 34.7 27.3 32.8"
        fill="none"
        stroke="var(--emp-ops-deep)"
        strokeWidth="1.3"
        strokeLinecap="round"
      />
      <path d="M21.7 34.6 V38.8 M26.3 34.6 V38.8" stroke="var(--avatar-light)" strokeWidth="1.2" strokeLinecap="round" />
      <circle cx="21.7" cy="39.5" r="0.9" fill="var(--avatar-light)" />
      <circle cx="26.3" cy="39.5" r="0.9" fill="var(--avatar-light)" />
    </>
  ),
}

/** 该 employee_id 是否有手绘头像 (无则走 identicon 兜底) */
export function hasHandDrawnAvatar(employeeId: string): boolean {
  return Object.prototype.hasOwnProperty.call(EMPLOYEE_AVATARS, employeeId)
}

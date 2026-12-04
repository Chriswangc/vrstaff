/**
 * ============================================================
 * assets/office/furniture.tsx — 办公室里的家具与桌面物件
 * ============================================================
 *
 * ⭐ 坐标系 = 桌面坐标系(viewBox 240×230), 所有零件共享它:
 *   头心 (120, 74) · 桌面远边 y=126 · 桌面近边 y=152 · 桌前沿 y=160
 *   共享坐标系是"人能坐在桌后面"的唯一保证 —— 各自定坐标的话,
 *   手会插进屏幕里、杯子会浮在桌子外面。
 *
 * ⭐ 桌面为什么是**梯形**而不是矩形:
 *   俯视 2.5D 的透视 —— 远端窄、近端宽。矩形会读成"正视图 + 地板贴图",
 *   梯形一眼就是"从上面斜着看下去"。
 *
 * ⭐ 屏幕是**家具**, 不是状态:
 *   显示器与键盘在所有状态里都在(它们是工位的组成部分),
 *   只有"屏幕里的代码条"才表示"有人在推进"。
 *   于是"屏幕亮着 = 有人在干活"这条读法始终成立,
 *   而空闲/排队/等审批时屏幕是暗的 —— 暗屏不撒谎, 亮屏才代表活动。
 *
 * ⚠️ 零件按状态出现, 且**互斥**:
 *   执行中 → 屏幕里的代码条在滚动(唯一的"在动"证据)
 *   等审批 → 桌上一份待批文件
 *   排队   → 桌上一张号码牌(**静止**, 排队不是"在动")
 *   空闲   → 桌上一个杯子, 杯口冒着热气
 *   未知   → 桌面**没有这些物件** —— 把"算不出来"画成"一杯热茶"就是在撒谎。
 *
 * ⚠️ 色值一律 var() 引用 tokens.css —— themeTokens.test.ts 禁止组件裸 hex。
 * ============================================================
 */

import type { ReactNode } from 'react'

// ------------------------------------------------------------
// 桌子
// ------------------------------------------------------------

/** 桌面 + 桌沿 + 前立面(近的压住远的) */
export function DeskTop() {
  return (
    <g className="office-desk-surface">
      {/* 前立面(朝向观众) */}
      <path d="M28 158 H212 L206 184 H32 Z" fill="var(--office-desk-front)" />
      {/* 桌沿厚度 */}
      <path d="M20 150 H220 L216 162 H24 Z" fill="var(--office-desk-edge)" />
      {/* 桌面(远端窄 / 近端宽 = 俯视透视) */}
      <path d="M42 126 H198 L220 152 H20 Z" fill="var(--office-desk-top)" />
    </g>
  )
}

/** 椅背(画在人**后面**, 于是人两侧会露出一圈椅背) */
export function ChairBack() {
  return (
    <g className="office-chair">
      <rect x="80" y="84" width="80" height="56" rx="18" fill="var(--office-chair)" />
    </g>
  )
}

// ------------------------------------------------------------
// 桌面设备
// ------------------------------------------------------------

/**
 * 显示器(在桌面左侧)。
 *
 * ⚠️ 屏幕内容放在**嵌套 <svg>** 里:
 *   嵌套 svg 自带视口裁剪, 于是"滚动的代码条"溢出屏幕时会被裁掉,
 *   不需要给每个工位造一个唯一的 clipPath id(那会在 9 个工位上制造 9 份 id)。
 *   嵌套视口 48×24 = 与 CSS keyframes 里的位移像素同一套用户单位。
 */
export function Monitor({ children }: { children?: ReactNode }) {
  return (
    <g className="office-monitor">
      {/* 底座 + 立柱 */}
      <rect x="42" y="136" width="24" height="5" rx="2.5" fill="var(--office-monitor-frame)" />
      <rect x="49" y="128" width="10" height="10" fill="var(--office-monitor-frame)" />
      {/* 屏框 */}
      <rect x="24" y="92" width="60" height="36" rx="5" fill="var(--office-monitor-frame)" />
      {/* 屏幕 */}
      <svg x="30" y="98" width="48" height="24" viewBox="0 0 48 24" overflow="hidden">
        <rect width="48" height="24" fill="var(--office-monitor-screen)" />
        {children}
      </svg>
    </g>
  )
}

/** 键盘(摊在桌面正中, 两只手落在它两端) */
export function Keyboard() {
  return (
    <g className="office-keyboard">
      <rect x="86" y="132" width="68" height="13" rx="4" fill="var(--office-keyboard)" />
      <path
        d="M94 138 H146"
        stroke="var(--border-default)"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </g>
  )
}

// ------------------------------------------------------------
// 桌面物件(按状态互斥出现)
// ------------------------------------------------------------

/** 杯子(空闲态) —— 杯口热气由 .office-steam 承担 */
export function Mug() {
  return (
    <g className="office-mug">
      <path
        d="M168 128 h20 v16 a6 6 0 0 1 -6 6 h-8 a6 6 0 0 1 -6 -6 Z"
        fill="var(--office-mug)"
      />
      <path
        d="M188 132 h6 a6 6 0 0 1 0 12 h-6"
        fill="none"
        stroke="var(--office-mug)"
        strokeWidth="3.4"
      />
    </g>
  )
}

/** 杯口热气(空闲态唯一的循环动画) */
export function Steam() {
  return (
    <g className="office-steam">
      <path
        d="M172 122 C177 116 170 112 175 105"
        fill="none"
        stroke="var(--text-tertiary)"
        strokeWidth="2.4"
        strokeLinecap="round"
        opacity="0.7"
      />
      <path
        d="M182 120 C187 114 180 110 185 103"
        fill="none"
        stroke="var(--text-tertiary)"
        strokeWidth="2.2"
        strokeLinecap="round"
        opacity="0.5"
      />
    </g>
  )
}

/** 待批文件(等审批态) —— 桌上一份摊开的纸 */
export function Paper() {
  return (
    <g className="office-paper">
      <g transform="rotate(-6 170 140)">
        <rect x="150" y="128" width="40" height="24" rx="3" fill="var(--office-paper)" />
        <path
          d="M156 135 H184 M156 142 H184 M156 148 H172"
          stroke="var(--border-default)"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </g>
    </g>
  )
}

/**
 * 号码牌(排队态) —— 立在桌面后沿的小卡。
 *
 * ⭐ 牌上的数字是**真实的** `active_task_count`:
 *   后端的工作态优先级是 running > awaiting_approval > queued ⇒
 *   一个员工被判为 queued 时, 他名下**没有**执行中/等审批的任务,
 *   active_task_count 精确等于"排队待跑的任务条数"。
 *
 * ⭐⭐ 2026-10-31 批次 8-U: 这句话**曾经是假的**, 现在才是真的 ——
 *   `active_task_count` 此前是 `len(active_tasks)`, 而 active_tasks 受
 *   limit 限制(概览 200 / 详情 50) ⇒ 数据量一超过上限, 牌上的数字
 *   **永久停在 50/200** ⇒ 注释断言的"精确等于"是句空话。
 *   ⇒ 后端改成**聚合计数**(不受 limit 影响)后, 这条注释才站得住。
 *   ⇒ 同族的假断言还有一条(8-U 一并记下): 办公室概览的"工作态"此前
 *   也是从**被截顶**的任务行推导的 ⇒ 超过 200 条非终态任务时,
 *   被截掉的员工会被判成"空闲"。现在工作态与计数都走聚合计数。
 *
 * ⚠️ 写成 `×N` 而不是裸数字: 裸数字会被读成"你是队里第 N 个",
 *   而这里根本**没有**名次这个数据(任务按任务排队, 不按人排队)。
 *   `×N` 读作"N 项", 与真实口径一致。
 */
export function NumberCard({ count }: { count: number }) {
  return (
    <g className="office-number-card">
      <rect x="152" y="100" width="36" height="40" rx="4" fill="var(--office-number-card)" />
      <path
        d="M152 112 H188"
        stroke="var(--office-desk-edge)"
        strokeWidth="2"
        strokeDasharray="4 3"
      />
      {count > 0 && (
        <text
          x="170"
          y="132"
          textAnchor="middle"
          fontSize="14"
          fontWeight="700"
          fill="var(--office-nameplate-text)"
        >
          ×{count}
        </text>
      )}
    </g>
  )
}

/** 屏幕里滚动的代码条(执行中) —— ⭐ 唯一的"在动"证据 */
export function CodeScroll() {
  return (
    <g className="office-code-scroll">
      <rect x="-14" y="6" width="26" height="4" rx="2" fill="var(--office-code-bar)" />
      <rect x="-14" y="14" width="18" height="3" rx="1.5" fill="var(--office-code-bar)" opacity="0.7" />
    </g>
  )
}

/** 打字光标(执行中) */
export function Caret() {
  return (
    <g className="office-caret">
      <rect x="8" y="13" width="3" height="5" rx="1" fill="var(--office-code-bar)" />
    </g>
  )
}

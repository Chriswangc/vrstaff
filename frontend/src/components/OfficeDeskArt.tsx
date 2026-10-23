/**
 * ============================================================
 * OfficeDeskArt.tsx — 一个工位的画面(桌子 + 人 + 桌面物件)
 * ============================================================
 *
 * ⭐ 绘制顺序就是物理顺序, 顺序错了人就会"穿模":
 *   椅背 → 身体 → 桌子 → 显示器/键盘 → 前臂 → 桌面物件
 *   · 桌子画在身体之后 ⇒ 桌面盖住下半身 ⇒ 人坐在桌后 ✓
 *   · 前臂画在桌子之后 ⇒ 手搭在桌面上 ✓
 *
 * ⭐ 四态 → 桌面物件(严格互斥, 见 assets/office/furniture.tsx):
 *   执行中 → 屏幕里的代码条在滚(唯一的动效证据)
 *   等审批 → 桌上一份待批文件
 *   排队   → 桌上一张号码牌(静止)
 *   空闲   → 桌上一个杯子, 杯口冒热气
 *   未知   → 桌上**什么都没有** —— 桌面留空才读得出"算不出来"
 *
 * ⚠️ 整个 SVG 是 aria-hidden: 状态信息全部由 HTML 承担
 *   (头顶徽标 + 名牌 + 悬停卡), 屏幕阅读器读到的是**语义**,
 *   而不是一堆没有文字的图形。
 * ============================================================
 */

import {
  Caret,
  ChairBack,
  CodeScroll,
  DeskTop,
  Keyboard,
  Monitor,
  Mug,
  NumberCard,
  Paper,
  Steam,
} from '../assets/office/furniture'
import OfficePerson from './OfficePerson'
import type { WorkState } from '../api/office'

interface OfficeDeskArtProps {
  employeeId: string
  state: WorkState
  /** 排队号码牌上的真实计数(active_task_count) */
  activeTaskCount: number
  /** 空工位(没有人、桌上也没有东西) */
  empty?: boolean
}

export default function OfficeDeskArt({
  employeeId,
  state,
  activeTaskCount,
  empty = false,
}: OfficeDeskArtProps) {
  if (empty) {
    // ⭐ 空工位: 只有一张空桌与一把空椅。桌上**不放显示器** ——
    //   放了就像"有人刚走开", 而我们要说的是"这个位置还没有人"。
    return (
      <svg
        className="office-desk-art office-desk-art-empty"
        viewBox="0 20 240 200"
        aria-hidden="true"
        focusable="false"
      >
        <ChairBack />
        <DeskTop />
      </svg>
    )
  }

  return (
    <svg
      className="office-desk-art"
      viewBox="0 20 240 200"
      aria-hidden="true"
      focusable="false"
    >
      <ChairBack />
      <OfficePerson employeeId={employeeId} layer="back" />
      <DeskTop />
      <Monitor>
        {/* ⭐ 代码条与光标都在**嵌套视口**里 —— 溢出屏幕会被自动裁掉 */}
        {state === 'running' ? (
          <>
            <CodeScroll />
            <Caret />
          </>
        ) : null}
      </Monitor>
      <Keyboard />
      <OfficePerson employeeId={employeeId} layer="front" />
      {state === 'awaiting_approval' ? <Paper /> : null}
      {state === 'queued' ? <NumberCard count={activeTaskCount} /> : null}
      {state === 'idle' ? (
        <>
          <Mug />
          <Steam />
        </>
      ) : null}
    </svg>
  )
}

/**
 * ============================================================
 * OfficeRoom.tsx — 房间外壳(墙 + 地)
 * ============================================================
 *
 * ⭐ 为什么墙与地是两个独立盒子, 而不是一张整景 SVG:
 *   墙的高度是固定的(比例稳定), 地的高度由"坐了几排工位"决定。
 *   分开之后, 房间高度随工位数自适应, 而墙上的窗/白板/时钟位置不动。
 *   如果画成一整张 SVG, 工位一多就得把整张图重画一遍。
 *
 * ⭐ 墙上的零件是**各自独立的 <svg>**, 靠 CSS 的百分比定位挂在墙上。
 *   它们不是一张整图 —— 那样窄屏上就得整体缩放, 窗会小到看不清。
 *
 * ⚠️ 地毯是**一层淡色椭圆**: 它给"工位区"一个视觉边界,
 *   免得九个工位像贴纸一样浮在地板上。
 * ============================================================
 */

import type { ReactNode } from 'react'
import {
  RoomClock,
  RoomCooler,
  RoomDoor,
  RoomPlant,
  RoomWhiteboard,
  RoomWindow,
} from '../assets/office/room'

export default function OfficeRoom({ children }: { children?: ReactNode }) {
  return (
    <div className="office-room">
      {/* ---------- 墙 ---------- */}
      <div className="office-room-wall">
        <RoomWindow className="office-room-window-a" />
        <RoomWindow className="office-room-window-b" />
        <RoomWhiteboard />
        <RoomClock />
        <RoomDoor />
      </div>

      {/* ---------- 地 ---------- */}
      <div className="office-room-floor">
        <div className="office-room-carpet" aria-hidden="true" />
        <RoomPlant />
        <RoomCooler />
        {children}
      </div>
    </div>
  )
}

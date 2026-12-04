/**
 * ============================================================
 * assets/office/room.tsx — 房间环境(墙上的东西 + 地上的东西)
 * ============================================================
 *
 * ⭐ 为什么每个零件返回的是**完整 <svg>** 而不是 <g> 片段:
 *   SVG 片段必须挂在某个 <svg> 里才会被浏览器当图形解析;
 *   直接把 <g>/<rect> 塞进 HTML 的 <div>, 浏览器会按未知 HTML 标签处理
 *   (React 会警告 "The tag <rect> is unrecognized in this browser")。
 *   所以每个零件自带 viewBox, 由外层的 CSS 决定它占多大 ——
 *   于是"墙高一点 / 房间窄一点"只改 CSS, 不用重画图。
 *
 * ⭐ 为什么这些是**装饰**而不是信息:
 *   窗户、白板、时钟、绿植、饮水机都不表达任何状态 ——
 *   它们只回答"这是一间办公室"。状态只由三处表达:
 *   头顶徽标 / 桌面物件 / 公告板汇总数字。
 *   所以它们的颜色刻意**避开**状态色相(绿/琥珀/红) ——
 *   否则"角落那盆绿植是绿的"会被读成"有人在忙"。
 *
 * ⚠️ 色值一律 var() 引用 tokens.css —— themeTokens.test.ts 禁止组件裸 hex。
 * ============================================================
 */

/** 每个零件的定位类(由 OfficeRoom 传入) */
interface RoomPartProps {
  /** 额外的定位类(如 office-room-window-a) */
  className?: string
}

// ------------------------------------------------------------
// 墙上的东西
// ------------------------------------------------------------

/** 窗(蓝天 + 窗棂 + 窗台) */
export function RoomWindow({ className = '' }: RoomPartProps) {
  return (
    <svg
      className={`office-room-window ${className}`.trim()}
      viewBox="0 0 160 120"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="4" y="4" width="152" height="112" rx="6" fill="var(--office-window-frame)" />
      <rect x="14" y="14" width="132" height="92" rx="3" fill="var(--office-window-sky)" />
      <path d="M80 14 V106 M14 60 H146" stroke="var(--office-window-frame)" strokeWidth="5" />
      <rect x="0" y="114" width="160" height="6" rx="3" fill="var(--office-baseboard)" />
    </svg>
  )
}

/** 白板(板书是抽象线条, 不写字 —— 写了就成假信息) */
export function RoomWhiteboard({ className = '' }: RoomPartProps) {
  return (
    <svg
      className={`office-room-whiteboard ${className}`.trim()}
      viewBox="0 0 200 110"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="4" y="4" width="192" height="100" rx="4" fill="var(--office-whiteboard-frame)" />
      <rect x="12" y="12" width="176" height="84" rx="2" fill="var(--office-whiteboard)" />
      <path
        d="M26 34 H96 M26 48 H150 M26 62 H120 M26 76 H74"
        stroke="var(--border-default)"
        strokeWidth="4"
        strokeLinecap="round"
      />
      <rect x="100" y="66" width="74" height="20" rx="4" fill="var(--office-carpet)" />
      <rect x="60" y="104" width="80" height="6" rx="3" fill="var(--office-whiteboard-frame)" />
    </svg>
  )
}

/** 挂钟(指针指在"有人在上班"的时段) */
export function RoomClock({ className = '' }: RoomPartProps) {
  return (
    <svg
      className={`office-room-clock ${className}`.trim()}
      viewBox="0 0 80 80"
      aria-hidden="true"
      focusable="false"
    >
      <circle
        cx="40"
        cy="40"
        r="36"
        fill="var(--office-whiteboard)"
        stroke="var(--office-whiteboard-frame)"
        strokeWidth="4"
      />
      <path d="M40 40 V20 M40 40 L56 48" stroke="var(--avatar-ink)" strokeWidth="3.5" strokeLinecap="round" />
      <circle cx="40" cy="40" r="3" fill="var(--avatar-ink)" />
    </svg>
  )
}

/** 门(通向走廊 —— 它是"这间办公室连着外面"的唯一暗示) */
export function RoomDoor({ className = '' }: RoomPartProps) {
  return (
    <svg
      className={`office-room-door ${className}`.trim()}
      viewBox="0 0 110 220"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="6" y="6" width="98" height="208" rx="4" fill="var(--office-door)" />
      <rect x="16" y="16" width="78" height="188" rx="3" fill="var(--office-wall)" opacity="0.7" />
      <rect x="30" y="30" width="50" height="46" rx="3" fill="var(--office-window-sky)" />
      <circle cx="88" cy="120" r="5" fill="var(--office-whiteboard-frame)" />
    </svg>
  )
}

// ------------------------------------------------------------
// 地上的东西
// ------------------------------------------------------------

/** 绿植(角落里) */
export function RoomPlant({ className = '' }: RoomPartProps) {
  return (
    <svg
      className={`office-room-plant ${className}`.trim()}
      viewBox="0 0 100 150"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M50 96 C22 82 14 54 26 34 C42 46 50 68 50 96 Z" fill="var(--office-plant-leaf)" />
      <path d="M50 96 C78 82 86 54 74 34 C58 46 50 68 50 96 Z" fill="var(--office-plant-leaf)" />
      <path d="M50 96 C40 70 44 40 56 26 C64 46 62 72 50 96 Z" fill="var(--office-plant-leaf)" />
      <path d="M28 96 H72 L66 142 H34 Z" fill="var(--office-plant-pot)" />
      <rect x="24" y="90" width="52" height="10" rx="4" fill="var(--office-plant-pot)" />
    </svg>
  )
}

/** 饮水机(角落另一侧) */
export function RoomCooler({ className = '' }: RoomPartProps) {
  return (
    <svg
      className={`office-room-cooler ${className}`.trim()}
      viewBox="0 0 70 140"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="18" y="6" width="34" height="34" rx="8" fill="var(--office-window-sky)" />
      <rect
        x="12"
        y="40"
        width="46"
        height="96"
        rx="6"
        fill="var(--office-whiteboard)"
        stroke="var(--office-baseboard)"
        strokeWidth="2"
      />
      <rect x="20" y="52" width="30" height="14" rx="3" fill="var(--office-window-sky)" />
      <path d="M28 74 H44" stroke="var(--office-baseboard)" strokeWidth="3" strokeLinecap="round" />
      <rect x="26" y="120" width="18" height="16" rx="3" fill="var(--office-baseboard)" />
    </svg>
  )
}

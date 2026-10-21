/**
 * ============================================================
 * EmployeeAvatar.tsx — 虚拟员工头像渲染
 * ============================================================
 *
 * 两条路径:
 *   1. 手绘 SVG (assets/employees) —— 5 个已注册的员工
 *   2. identicon 兜底 —— 由 employee_id 确定性生成
 *
 * ⭐ 为什么必须有兜底:
 *   员工注册表是**运行时发现**的 (pkgutil 扫 app/domain/employees_profiles),
 *   新增一个 profile 就会多一个 employee_id, 而手绘头像不可能预先覆盖。
 *   缺了兜底, 新员工会渲染成空白方块 —— 那正是"占位图"反模式。
 *
 * ⭐ identicon 的确定性要求:
 *   同一个 employee_id 在任何会话、任何时刻都必须生成**同一张图**,
 *   否则员工在侧栏和名册卡里会长得不一样, 用户会以为是两个人。
 *   因此用 FNV-1a 哈希, 不用 Math.random / Date.now。
 */

import { memo } from 'react'
import { EMPLOYEE_AVATARS, hasHandDrawnAvatar } from '../assets/employees'

/** FNV-1a 32 位哈希 —— 确定性, 跨会话稳定 */
function fnv1a(input: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i)
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return h >>> 0
}

/** identicon 网格边长 (奇数, 便于左右镜像) */
const GRID = 5

/**
 * 由 employee_id 生成 5×5 对称网格。
 *
 * 为什么要镜像: 只取左半 3 列, 右半由它翻转得到。共享边界的图形人类
 * 天然觉得"像个脸/像只动物", 而纯随机噪声看着像故障。
 */
function identiconCells(employeeId: string): boolean[] {
  const h = fnv1a(employeeId)
  const cells: boolean[] = []
  const half = Math.ceil(GRID / 2) // 3

  for (let y = 0; y < GRID; y++) {
    const row: boolean[] = []
    for (let x = 0; x < half; x++) {
      // 每个格子取 1 bit, 从低位依次取
      const bitIndex = y * half + x
      row.push(((h >>> bitIndex) & 1) === 1)
    }
    // 镜像补齐右半 (中间列不自镜像)
    const full = [...row]
    for (let x = half - 1; x >= 0; x--) {
      full.push(row[x])
    }
    cells.push(...full.slice(0, GRID))
  }
  return cells
}

export type EmployeeStatus = 'busy' | 'idle'

interface EmployeeAvatarProps {
  employeeId: string
  size?: number
  /** 忙碌时在右下角显示状态灯 (全站 4 个允许辉光的位置之一) */
  status?: EmployeeStatus
  className?: string
  /** 无障碍名; 缺省用 employeeId */
  title?: string
}

function EmployeeAvatarImpl({
  employeeId,
  size = 40,
  status,
  className,
  title,
}: EmployeeAvatarProps) {
  const handDrawn = hasHandDrawnAvatar(employeeId)
  const dotSize = Math.max(8, Math.round(size * 0.26))

  return (
    <span
      className={className}
      style={{ position: 'relative', display: 'inline-flex', flexShrink: 0 }}
    >
      {handDrawn ? (
        <svg
          width={size}
          height={size}
          viewBox="0 0 48 48"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
          role="img"
          aria-label={title ?? employeeId}
          style={{ display: 'block' }}
        >
          {EMPLOYEE_AVATARS[employeeId]}
        </svg>
      ) : (
        <Identicon employeeId={employeeId} size={size} title={title} />
      )}

      {/* ⭐ 工作状态动态反馈: busy = 状态灯(呼吸) + 头像外圈脉冲波。
          脉冲环属于"允许辉光"的在线灯语义(tokens.css), 不作装饰;
          reduced-motion 下整环淡出, 只留静态呼吸点。 */}
      {status === 'busy' && (
        <span
          aria-hidden="true"
          className="avatar-pulse"
          style={{
            position: 'absolute',
            inset: -3,
            borderRadius: '28%',
            border: `1.5px solid var(--success)`,
          }}
        />
      )}

      {status && (
        <span
          aria-hidden="true"
          className={status === 'busy' ? 'status-ring-live status-dot-live' : undefined}
          style={{
            position: 'absolute',
            right: -1,
            bottom: -1,
            width: dotSize,
            height: dotSize,
            borderRadius: '50%',
            background: status === 'busy' ? 'var(--success)' : 'var(--text-disabled)',
            border: '2px solid var(--bg-subtle)',
            ...(status === 'busy' ? {} : { boxShadow: 'none' }),
          }}
        />
      )}
    </span>
  )
}

/**
 * 兜底头像: 由 employee_id 确定性生成的几何图案
 *
 * ⭐⭐ 与手绘头像**共用同一块底板** (2026-10-21 浅色迁移时修):
 *   旧版兜底头像是"直角白方块 + 灰色格子铺满整块", 于是同一个名册里
 *   新员工的头像和 5 个手绘头像**不像一家人**:
 *   · 剪影是直角方块, 手绘那边是圆角矩形 (rx=11)
 *   · 灰格铺满整块 → 视觉重量远大于手绘头像(手绘图只占中间, 四周有底板)
 *   · 灰色格子在浅色纸面上读起来像"图片加载坏了"
 *   实测截图: 名册卡阵里"深度研究员"的兜底头像是一个大号马赛克方块,
 *   旁边五个手绘头像都是小巧的圆形人像 —— 一眼就像坏图。
 *
 *   现在的规则: **底板逐项照抄 assets/employees 的 TILE**(同 viewBox /
 *   同圆角 / 同填充 / 同描边), 只把图案画在中间 —— 于是新员工的头像
 *   一眼看过去就是"这个产品里的人", 而不是"一个占位块"。
 */
function Identicon({ employeeId, size, title }: { employeeId: string; size: number; title?: string }) {
  const cells = identiconCells(employeeId)
  // ⭐ 统一用 48×48 坐标系(与手绘头像一致) → 底板几何可以逐字对齐,
  //   尺寸只是整体缩放, 内部比例永远不变。
  const VB = 48
  const TILE = { x: 1.5, y: 1.5, w: 45, h: 45, rx: 11 }
  /** 图案区边长: 占底板 ~58% —— 居中留白, 与"人物坐在底板里"同一构图 */
  const AREA = 26
  const areaX = (VB - AREA) / 2
  const unit = AREA / GRID
  /** 格子之间留一道缝, 否则远看是一块糊死的色块 */
  const gap = unit * 0.2

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${VB} ${VB}`}
      role="img"
      aria-label={title ?? employeeId}
      style={{ display: 'block' }}
    >
      {/* 底板: 与 assets/employees/index.tsx 的 TILE 逐项一致 */}
      <rect
        x={TILE.x}
        y={TILE.y}
        width={TILE.w}
        height={TILE.h}
        rx={TILE.rx}
        fill="var(--bg-active)"
        stroke="var(--border-default)"
        strokeWidth={1}
      />
      {cells.map((filled, i) =>
        filled ? (
          <rect
            key={i}
            x={areaX + (i % GRID) * unit + gap / 2}
            y={areaX + Math.floor(i / GRID) * unit + gap / 2}
            width={unit - gap}
            height={unit - gap}
            rx={1.4}
            fill="var(--brand-text)"
          />
        ) : null,
      )}
    </svg>
  )
}

export const EmployeeAvatar = memo(EmployeeAvatarImpl)

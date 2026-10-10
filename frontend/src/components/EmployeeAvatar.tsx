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

/** 兜底头像: 由 employee_id 确定性生成的几何图案 */
function Identicon({ employeeId, size, title }: { employeeId: string; size: number; title?: string }) {
  const cells = identiconCells(employeeId)
  const unit = size / GRID
  // 留 1px 内缩, 免得图案贴边显得挤
  const inset = Math.max(0.5, size * 0.012)

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      role="img"
      aria-label={title ?? employeeId}
      style={{ display: 'block' }}
    >
      <rect
        width={size}
        height={size}
        rx={3}
        fill="var(--bg-subtle)"
        stroke="var(--border-default)"
        strokeWidth={1}
      />
      {cells.map((filled, i) =>
        filled ? (
          <rect
            key={i}
            x={(i % GRID) * unit + inset}
            y={Math.floor(i / GRID) * unit + inset}
            width={unit - inset * 2}
            height={unit - inset * 2}
            fill="var(--text-tertiary)"
          />
        ) : null
      )}
    </svg>
  )
}

export const EmployeeAvatar = memo(EmployeeAvatarImpl)

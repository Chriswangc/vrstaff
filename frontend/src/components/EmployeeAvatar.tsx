/**
 * ============================================================
 * EmployeeAvatar.tsx — 虚拟员工头像（确定性 identicon）
 * ============================================================
 *
 * ⭐ 为什么只有一条路（2026-12-07 切片 2 · 2e：删除「写死的员工美术资产」）:
 *   旧形态有一份**按 employee_id 写死**的手绘 SVG 注册表（5 张头像）：
 *   它把「本产品有哪些岗位」写进了前端产品代码 ⇒ 换一个垂类就得改前端
 *   —— 与后端那 599 行 Python 领域画像是同一种病，只是换了个地方住。
 *   规约把「写死的员工美术资产」列进**切片 2 的删除清单**，同时把
 *   「领域包自定义头像与美术资产」列为**不在范围内** ⇒
 *   两句合起来就是终态：**前端不持有任何岗位专属美术**。
 *
 * ⭐ 确定性是第一要务:
 *   identicon 早期版本用 Math.random()，于是员工在侧栏和名册卡里
 *   长成两个人 —— 用户以为是两个员工。确定性（FNV-1a）保住这一点：
 *   同一个 employee_id，任何会话、任何时刻都必须生成**同一张图**。
 *
 * ⭐ 与「占位图反模式」的距离:
 *   底板与图案留白的比例保持不变（见 Identicon）⇒ 新员工的头像
 *   看起来是「这个产品里的人」，而不是「一个占位块」。
 * ============================================================
 */

import { memo } from 'react'
import { cssVars } from '../theme/cssVars'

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
 * 为什么镜像: 只取左半 3 列, 右半由它翻转得到. 共享边界的图形人类
 * 天然觉得"像个脸/像只动物", 而纯随机噪声看着像故障.
 */
function identiconCells(employeeId: string): boolean[] {
  const h = fnv1a(employeeId)
  const cells: boolean[] = []
  const half = Math.ceil(GRID / 2) // 3

  for (let y = 0; y < GRID; y++) {
    const row: boolean[] = []
    for (let x = 0; x < half; x++) {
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
  const dotSize = Math.max(8, Math.round(size * 0.26))

  return (
    <span
      className={`fe-avatar-wrap${className ? ` ${className}` : ''}`}
    >
      <Identicon employeeId={employeeId} size={size} title={title} />

      {/* ⭐ 工作状态动态反馈: busy = 状态灯(呼吸) + 头像外圈脉冲波。
          脉冲环属于"允许辉光"的在线灯语义(tokens.css), 不作装饰;
          reduced-motion 下整环淡出, 只留静态呼吸点. */}
      {status === 'busy' && (
        <span
          aria-hidden="true"
          className="avatar-pulse"
        />
      )}

      {status && (
        <span
          aria-hidden="true"
          className={`fe-avatar-status fe-size fe-bg${status === 'busy' ? ' status-ring-live status-dot-live' : ''}`}
          style={cssVars({
            '--fe-size': dotSize,
            '--fe-bg': status === 'busy' ? 'var(--success)' : 'var(--text-disabled)',
          })}
        />
      )}
    </span>
  )
}

/**
 * 头像图形: 由 employee_id 确定性生成的几何图案.
 *
 * ⭐ 底板(圆角方 tile) + 图案留白:
 *   图案区只占底板 ~58% —— 居中留白, 图案不铺满 ⇒ 看起来像头像,
 *   而不是一块坏掉的图.
 */
function Identicon({ employeeId, size, title }: { employeeId: string; size: number; title?: string }) {
  const cells = identiconCells(employeeId)
  // 统一用 48×48 坐标系 ⇒ 底板几何固定, 尺寸只是整体缩放, 内部比例永远不变。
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
      className="employees-avatar"
    >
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

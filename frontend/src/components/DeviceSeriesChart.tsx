/**
 * ============================================================
 * DeviceSeriesChart.tsx — 测点时序折线图 (设备详情抽屉, 纯 SVG)
 * ============================================================
 *
 * ⭐ 为什么用纯 SVG 而不是图表库:
 *   设备详情一次要画 N 个测点的小图, 引入 canvas 图表库会让 jsdom 单测
 *   拿不到几何 (测试只能断言"调用了库")。SVG 是确定性输出, 且不需要
 *   resize 监听即可在抽屉里自适应宽度。
 *   正常范围画成浅绿带 (--success 10%) —— 越界的点人能一眼看出来。
 *
 * 样式层: styles/views/ops.css (.device-series-svg / -line / -band)。
 */

import { useMemo } from 'react'
import type { SeriesPoint } from '../api/operations'

interface Props {
  points: SeriesPoint[]
  unit?: string
  normalMin?: number | null
  normalMax?: number | null
  label: string
}

const VIEW_W = 560
const VIEW_H = 160
const PAD = 8

export default function DeviceSeriesChart({ points, unit, normalMin, normalMax, label }: Props) {
  const geom = useMemo(() => {
    if (!points || points.length === 0) return null
    const vals = points.map((p) => p.value)
    let lo = Math.min(...vals)
    let hi = Math.max(...vals)
    if (typeof normalMin === 'number') lo = Math.min(lo, normalMin)
    if (typeof normalMax === 'number') hi = Math.max(hi, normalMax)
    if (hi === lo) {
      hi += 1
      lo -= 1
    }
    const x = (i: number) =>
      points.length === 1 ? VIEW_W / 2 : PAD + (i * (VIEW_W - 2 * PAD)) / (points.length - 1)
    const y = (v: number) => PAD + (1 - (v - lo) / (hi - lo)) * (VIEW_H - 2 * PAD)
    const poly = points.map((p, i) => `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ')
    let band: string | null = null
    if (typeof normalMin === 'number' && typeof normalMax === 'number') {
      const top = Math.min(y(normalMax), y(normalMin))
      const bottom = Math.max(y(normalMax), y(normalMin))
      band = `M ${PAD} ${top.toFixed(1)} H ${VIEW_W - PAD} V ${bottom.toFixed(1)} H ${PAD} Z`
    }
    return { poly, band }
  }, [points, normalMin, normalMax])

  if (!geom) {
    return (
      <div className="device-series-chart">
        <span className="ops-muted">暂无读数</span>
      </div>
    )
  }

  return (
    <div className="device-series-chart">
      <svg
        className="device-series-svg"
        viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`${label} 最近 ${points.length} 个读数${unit ? `（${unit}）` : ''}`}
      >
        {geom.band && <path className="device-series-band" d={geom.band} />}
        <polyline className="device-series-line" points={geom.poly} />
      </svg>
    </div>
  )
}

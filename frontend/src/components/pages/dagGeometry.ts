/**
 * dagGeometry.ts — DAG 画布的连线几何 (纯函数, **不依赖 React**)
 *
 * ⭐⭐ 为什么要有这个模块 (批次 8-G 实测出来的):
 *
 *   1. **「连线不许穿过无关节点盒」这条性质原本没人守**, 而它必须能被**单测**断言
 *      ⇒ 几何计算必须能从组件里拆出来 (纯函数 + 确定性)。
 *
 *   2. **「图例不许说谎」需要一份共享样式常量**:
 *      旧实现里画布与图例各写各的 (画布用 `strokeDasharray={e.main ? '6 5' : '3 4'}`,
 *      图例却写「实线 = 主链路」—— 而图上**一条实线都没有**)。
 *      ⇒ 现在两边都读 `EDGE_STYLE` 这一份, 图例**没有可能**再说谎。
 *
 *   3. **「不许静默丢边」**: 旧实现里 `edgeLine()` 找不到节点就 `return null`,
 *      那条边**无声消失** —— 不报错、不告警、计数对不上也没人知道。
 *      ⇒ 现在几何层对「节点不存在」返回 `kind: 'unresolved'`,
 *      组件把它**画出来**并打上专属 testid ⇒ 丢边从"看不见"变成"看得见"。
 *
 * ⚠️ 坐标系: 所有几何都在 SVG **viewBox 坐标**里 (不是屏幕像素) ——
 *   节点盒是 `DAG_NODE_W × DAG_NODE_H` 的矩形, 边是节点之间的连线。
 */

import { DAG_NODE_H, DAG_NODE_W, type DagEdge, type DagNode } from './dagTopology'

export interface Point {
  x: number
  y: number
}

export interface Box {
  x: number
  y: number
  w: number
  h: number
}

/** 边的视觉规格 —— 画布与图例**共用这一份**。 */
export interface EdgeStyle {
  strokeWidth: number
  dasharray: string
  /** 主链路边带极简流动动画; 条件边静止 (动效克制纪律)。 */
  animated: boolean
}

export const EDGE_STYLE: Record<'main' | 'conditional', EdgeStyle> = {
  main: { strokeWidth: 1.6, dasharray: '6 5', animated: true },
  conditional: { strokeWidth: 1, dasharray: '3 4', animated: false },
}

/** 边在四邻盒子之间走线时留的通道宽度 (px)。 */
const CHANNEL_GAP = 15

/**
 * ⭐ 端点盒子的**容忍收缩量** (px)。
 *
 * 端点盒是这条边**自己的**盒子 —— 线从它的边界出入是**正常连线形态**,
 * 不该算"穿过"。收缩一点, 让"出入"与"穿过去"区分得开。
 *
 * ⚠️ 对**第三方**盒子不收缩: 贴着别人的盒子边走 = 视觉上仍然"碰到了"它,
 *   而节点是白底不透明的 ⇒ 线会被遮住 ⇒ 读图的人会以为那条线连着那个节点。
 *   这正是 8-G 实测到的"45 处穿越"造成的误读。
 */
const ENDPOINT_TOLERANCE = 0.5

/**
 * 全图通用的水平通道 (y 坐标) —— 必须是**整幅画布上都没有盒子**的行。
 *
 * 实测布局里的空行 (见 dagTopology.ts 的坐标):
 *   y∈[0,30)    顶部 (knowledge_agent 从 30 才开始)
 *   y∈(62,80)   supervisor 与 knowledge_agent 之间
 *   y∈(122,150) business_agent 与 troubleshooting 之间
 *   y∈(520,550) 员工列底部与 general_conversation 之间
 */
const GLOBAL_H_CHANNELS = [535, 71, 135, 15]

type Side = 'left' | 'right' | 'top' | 'bottom'

/** 盒子在某一边上的锚点 (中点)。 */
export function anchor(box: Box, side: Side): Point {
  switch (side) {
    case 'left':
      return { x: box.x, y: box.y + box.h / 2 }
    case 'right':
      return { x: box.x + box.w, y: box.y + box.h / 2 }
    case 'top':
      return { x: box.x + box.w / 2, y: box.y }
    case 'bottom':
      return { x: box.x + box.w / 2, y: box.y + box.h }
  }
}

/** 盒子向内收缩 (用于容忍"端点出入")。 */
function shrinkBox(box: Box, d: number): Box {
  return { x: box.x + d, y: box.y + d, w: box.w - 2 * d, h: box.h - 2 * d }
}

/**
 * 线段是否**进入**矩形内部 (Liang-Barsky 裁剪)。
 *
 * @param inset 盒子的收缩量 —— 0 表示"贴边即算进入"。
 */
export function segmentHitsBox(p1: Point, p2: Point, box: Box, inset = 0): boolean {
  const xmin = box.x + inset
  const xmax = box.x + box.w - inset
  const ymin = box.y + inset
  const ymax = box.y + box.h - inset
  if (xmax <= xmin || ymax <= ymin) return false

  const dx = p2.x - p1.x
  const dy = p2.y - p1.y
  let t0 = 0
  let t1 = 1
  const p = [-dx, dx, -dy, dy]
  const q = [p1.x - xmin, xmax - p1.x, p1.y - ymin, ymax - p1.y]
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) {
      if (q[i] < 0) return false
      continue
    }
    const r = q[i] / p[i]
    if (p[i] < 0) {
      if (r > t1) return false
      if (r > t0) t0 = r
    } else {
      if (r < t0) return false
      if (r < t1) t1 = r
    }
  }
  return t1 >= t0
}

export interface BoxRef {
  id: string
  box: Box
}

/**
 * ⭐ 折线穿过了哪些盒子。
 *
 * @param endpointIds 这条边**自己的**端点节点 id ——
 *   它们用收缩后的盒子参与判定 (出入不算穿过),
 *   其余盒子用完整盒子 (贴边即算穿过)。
 */
export function pathCrossings(
  points: Point[],
  boxes: BoxRef[],
  endpointIds: string[] = [],
): string[] {
  const endpointSet = new Set(endpointIds)
  const hits: string[] = []
  for (const { id, box } of boxes) {
    const effective = endpointSet.has(id) ? shrinkBox(box, ENDPOINT_TOLERANCE) : box
    for (let i = 0; i + 1 < points.length; i++) {
      if (segmentHitsBox(points[i], points[i + 1], effective)) {
        hits.push(id)
        break
      }
    }
  }
  return hits
}

/** 去掉连续重复点 (零长线段会让碰撞检查误判)。 */
function simplify(points: Point[]): Point[] {
  const out: Point[] = []
  for (const p of points) {
    const last = out[out.length - 1]
    if (!last || last.x !== p.x || last.y !== p.y) out.push(p)
  }
  return out
}

/** 折线 → SVG path 指令 (直角折线; 圆角要额外做弧线碰撞, 收益不抵复杂度)。 */
export function pointsToPath(points: Point[]): string {
  if (!points.length) return ''
  const [head, ...rest] = points
  return `M ${head.x} ${head.y}` + rest.map((p) => ` L ${p.x} ${p.y}`).join('')
}

/** 折线总长。 */
function pathLength(points: Point[]): number {
  let total = 0
  for (let i = 0; i + 1 < points.length; i++) {
    total += Math.hypot(points[i + 1].x - points[i].x, points[i + 1].y - points[i].y)
  }
  return total
}

interface Candidate {
  points: Point[]
  sourceSide: Side
  targetSide: Side
}

/**
 * ⭐ 生成一条边的**候选路径** (确定性顺序)。
 *
 * 三种形态:
 *   · **直线** —— 源锚点与目标锚点直接相连 (16 种锚点组合)。
 *     锚点取在盒子的四条边上, 所以"从哪个角进出"也是一种可选项 ——
 *     例: `闲聊短路 → safety` 从 general 的**底边**出、从 safety 的**顶边**进,
 *     直线就能从员工列下方掠过, 不必绕一个大圈。
 *   · **L 形** —— 从源的左/右缘水平走到竖直通道, 再竖着走到目标的高度, 最后横向进入目标。
 *     适合「同列或邻列」的回环 (例: supervisor → 员工)。
 *   · **V 形** —— 从源的上/下缘竖着走到一条水平通道, 横穿过去, 再竖着下来进入目标。
 *     适合「跨多列」的回环 (例: safety_compliance → supervisor)。
 *
 * ⚠️ 通道坐标**由节点的列位置推导** (列与列之间的间隙中线), 不是手抄的 ——
 *   坐标一改, 路由自动跟着改。
 */
function candidatesFor(a: Box, b: Box, channels: number[]): Candidate[] {
  const out: Candidate[] = []

  // ---- 1. 直线: 16 种锚点组合 ----
  // 生成顺序 = 优先级; 「右缘 → 左缘」排在最前 (与旧实现一致),
  // 同长度时它会胜出 (择优用严格小于, 先到先得)。
  const straightSourceSides: Side[] = ['right', 'left', 'bottom', 'top']
  const straightTargetSides: Side[] = ['left', 'right', 'top', 'bottom']
  for (const sourceSide of straightSourceSides) {
    for (const targetSide of straightTargetSides) {
      out.push({
        points: [anchor(a, sourceSide), anchor(b, targetSide)],
        sourceSide,
        targetSide,
      })
    }
  }

  // ---- 2. L 形 与 V 形 ----
  const targetSides: Side[] = ['left', 'right']
  const sourceSides: Side[] = ['left', 'right', 'top', 'bottom']

  for (const targetSide of targetSides) {
    const bAnchor = anchor(b, targetSide)
    // 通道 = 列间隙中线 + 贴着目标盒的局部偏移
    const xChannels = Array.from(
      new Set([
        ...channels,
        targetSide === 'left' ? b.x - CHANNEL_GAP : b.x + b.w + CHANNEL_GAP,
        targetSide === 'left' ? b.x - 20 : b.x + b.w + 20,
      ]),
    )

    for (const sourceSide of sourceSides) {
      const aAnchor = anchor(a, sourceSide)
      for (const xc of xChannels) {
        if (sourceSide === 'left' || sourceSide === 'right') {
          // L 形: 源侧缘 → 横到通道 → 竖到目标高度 → 横向进入目标
          out.push({
            points: [aAnchor, { x: xc, y: aAnchor.y }, { x: xc, y: bAnchor.y }, bAnchor],
            sourceSide,
            targetSide,
          })
        } else {
          // V 形: 源顶/底 → 竖到水平通道 → 横到竖直通道 → 竖到目标高度 → 横向进入目标
          const yChannels = [
            a.y - 20,
            a.y - 40,
            a.y + a.h + 20,
            a.y + a.h + 40,
            ...GLOBAL_H_CHANNELS,
          ]
          for (const yh of yChannels) {
            out.push({
              points: [
                aAnchor,
                { x: aAnchor.x, y: yh },
                { x: xc, y: yh },
                { x: xc, y: bAnchor.y },
                bAnchor,
              ],
              sourceSide,
              targetSide,
            })
          }
        }
      }
    }
  }
  return out
}

/**
 * ⭐ 由节点的列位置推导**列间隙通道**。
 *
 * 两个相邻列之间那条窄缝 (实测 14~30px) 正是走线的好地方 ——
 * 线贴着列缝走, 既不压节点盒, 也不会绕出半个画布。
 */
export function columnChannels(nodes: DagNode[]): number[] {
  const xs = Array.from(new Set(nodes.map((n) => n.x))).sort((a, b) => a - b)
  const out: number[] = []
  for (let i = 0; i + 1 < xs.length; i++) {
    const gapStart = xs[i] + DAG_NODE_W
    const gapEnd = xs[i + 1]
    if (gapEnd - gapStart >= 10) out.push(Math.round((gapStart + gapEnd) / 2))
  }
  return out
}

export type EdgeKind = 'straight' | 'routed' | 'unresolved'

export interface EdgeGeometry {
  /** 稳定的元素标识 (测试用)。 */
  testId: string
  from: string
  to: string
  main: boolean
  /**
   * ⭐ 描述**形状**: `straight` = 两点直线; `routed` = 折线 (≥3 个点);
   *   `unresolved` = 端点节点不存在 (画的是异常兜底线)。
   *
   * ⚠️ 不要用"原直线是否被否决"来定义它 —— 8-G 实测踩过:
   *   最短无碰撞路径可能选中一条**换了锚点**的直线 (仍是两点),
   *   若按"是否绕行"标记, 就会出现"标成 routed 却是两点直线"的自相矛盾。
   */
  kind: EdgeKind
  /** 原「右缘 → 左缘」直线被否决 ⇒ 这条边是**被迫改道**的。 */
  detoured: boolean
  points: Point[]
  path: string
  /** 这条线穿过的**无关**节点盒 (应当为空)。 */
  hits: string[]
}

/**
 * ⭐ 算出全部边的几何。
 *
 * 规则:
 *   1. **原直线优先** —— 「右缘 → 左缘」不撞任何盒子就用它 (与旧实现一致)。
 *   2. **否则改道** —— 在全部候选里取**最短的那条无碰撞路径**。
 *      ⭐ 为什么要"最短"而不是"第一条": 8-G 实测,
 *        若按生成顺序取, `闲聊短路 → safety` 会挑到"目标旁边的通道",
 *        绕出一条横穿下半张画布的长线; 而贴着**列间隙**走只要 810 单位,
 *        视觉上是"绕过员工列", 不是"绕过整个画布"。
 *   3. **节点不存在 ⇒ `kind: 'unresolved'`** —— 绝不静默丢边。
 */
export function computeEdgeGeometry(nodes: DagNode[], edges: DagEdge[]): EdgeGeometry[] {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const allBoxes: BoxRef[] = nodes.map((n) => ({
    id: n.id,
    box: { x: n.x, y: n.y, w: DAG_NODE_W, h: DAG_NODE_H },
  }))
  const channels = columnChannels(nodes)

  return edges.map((e) => {
    const a = byId.get(e.from)
    const b = byId.get(e.to)
    const base = {
      testId: `dag-edge-${e.from}-${e.to}`,
      from: e.from,
      to: e.to,
      main: !!e.main,
    }

    if (!a || !b) {
      // ⭐ 节点缺失 ⇒ **不许静默丢边**。
      //   这里给它一条**可见的兜底线** (从画布角上指到已知的那一端),
      //   组件会用异常色把它画出来 ⇒ "这条边画不出来"变成看得见的事件,
      //   而不是元素计数对不上却没人知道。
      const fromPoint = a
        ? { x: a.x + DAG_NODE_W / 2, y: a.y + DAG_NODE_H / 2 }
        : { x: 0, y: 0 }
      const toPoint = b
        ? { x: b.x, y: b.y + DAG_NODE_H / 2 }
        : { x: 0, y: 0 }
      return {
        ...base,
        kind: 'unresolved' as const,
        detoured: false,
        points: [fromPoint, toPoint],
        path: pointsToPath([fromPoint, toPoint]),
        hits: [],
      }
    }

    const ba: Box = { x: a.x, y: a.y, w: DAG_NODE_W, h: DAG_NODE_H }
    const bb: Box = { x: b.x, y: b.y, w: DAG_NODE_W, h: DAG_NODE_H }
    const endpoints = [a.id, b.id]

    const straight: Point[] = [
      { x: ba.x + DAG_NODE_W, y: ba.y + DAG_NODE_H / 2 },
      { x: bb.x, y: bb.y + DAG_NODE_H / 2 },
    ]

    if (pathCrossings(straight, allBoxes, endpoints).length === 0) {
      return {
        ...base,
        kind: 'straight' as const,
        detoured: false,
        points: straight,
        path: pointsToPath(straight),
        hits: [],
      }
    }

    let best: { points: Point[]; length: number } | null = null
    for (const cand of candidatesFor(ba, bb, channels)) {
      const pts = simplify(cand.points)
      if (pathCrossings(pts, allBoxes, endpoints).length > 0) continue
      const length = pathLength(pts)
      // 严格小于 ⇒ 同长度时**先生成的胜出** (「右缘→左缘」直线排在最前)
      if (!best || length < best.length) best = { points: pts, length }
    }

    if (best) {
      return {
        ...base,
        // ⭐ kind 描述**形状**: 两点 = 直线; ≥3 点 = 折线。
        kind: best.points.length >= 3 ? ('routed' as const) : ('straight' as const),
        detoured: true,
        points: best.points,
        path: pointsToPath(best.points),
        hits: [],
      }
    }

    // 所有候选都撞盒 ⇒ 退回直线, 但**把撞到的盒子记下来** (可见, 不无声)。
    const hits = pathCrossings(straight, allBoxes, endpoints)
    return {
      ...base,
      kind: 'straight' as const,
      detoured: true,
      points: straight,
      path: pointsToPath(straight),
      hits,
    }
  })
}

/**
 * ============================================================
 * officeFit.ts — 办公室「适应一屏」的缩放计算 (纯函数)
 * ============================================================
 *
 * ⭐ 为什么单独抽出来 (而不是留在组件里):
 *   缩放系数是「9 个工位能不能装进一屏」的唯一开关, 而它算错了
 *   **只有真浏览器里才看得见** —— jsdom 没有布局引擎 ⇒ 量不出
 *   scrollHeight / clientHeight, 单测里那段数学等于没人守。
 *   ⇒ 抽成纯函数 ⇒ 单测能直接验它的**不变式**, 不必开浏览器。
 *
 * ⭐ 守的三条不变式 (每条都有对应用例, 见 tests/officeFit.test.ts):
 *   ① **只缩不放**: 系数 ≤ 1 —— 放大到 1 以上场景会失真。
 *   ② **一屏装得下**: 场景上缘 + 场景占位高度 + 场景下边距 ≤ 内容盒高度
 *      ⇒ 页面的 scrollHeight ≤ clientHeight (设计 P1-2 的验收线)。
 *   ③ **占位不低于画出来的高度**: 占位高度 ≥ 房间自然高度 × 系数
 *      ⇒ 缩放后的房间不会被自己的占位裁掉一截
 *      (transform 不改布局高度 ⇒ 占位盒就是裁切边界)。
 */

export interface OfficeFitInput {
  /** 房间的自然高度 (未缩放; transform 不改布局高度 ⇒ 量的就是这个)。 */
  roomHeight: number
  /** 房间的自然宽度 (未缩放)。 */
  roomWidth: number
  /** 页面**内容盒**的高度 (clientHeight 扣掉上下内边距)。 */
  contentHeight: number
  /** 页面内容盒的宽度 (clientWidth 扣掉左右内边距)。 */
  contentWidth: number
  /** 场景盒上缘在内容盒里的偏移 (场景上面还有页头与公告板)。 */
  sceneTop: number
  /** 场景自己的下外边距 (页面里它是最后一个孩子 ⇒ 这段空白也计入 scrollHeight)。 */
  sceneMarginBottom: number
  /**
   * 余量 (px): 留给取整误差、字体到位、滚动条消失后房间变宽。
   * ⚠️ 必须 ≥ 1 —— 占位高度是**向上取整**的, 余量 0 时不变式 ② 可能差 1px。
   */
  slack?: number
}

export interface OfficeFit {
  /** 缩放系数 (≤ 1)。 */
  scale: number
  /** 场景的占位高度 (px) —— transform 不改布局高度, 不显式收就还是滚。 */
  height: number
}

/** 房间的最小尺寸: 小于它说明还没量到 (首帧 / 宽度为 0), 不能拿来算比例。 */
const MIN_ROOM = 120
/** 可用空间的下限: 小于它说明这一屏根本放不下 ⇒ 不缩 (缩了也装不下)。 */
const MIN_AVAILABLE = 120
/** 默认余量 (px)。 */
export const DEFAULT_FIT_SLACK = 4

export function computeOfficeFit(input: OfficeFitInput): OfficeFit | null {
  const {
    roomHeight,
    roomWidth,
    contentHeight,
    contentWidth,
    sceneTop,
    sceneMarginBottom,
    slack = DEFAULT_FIT_SLACK,
  } = input

  // ⚠️ 量不到 (还没布局 / 宽度为 0) ⇒ 不写数进去, 保持现状。
  if (!Number.isFinite(roomHeight) || !Number.isFinite(roomWidth)) return null
  if (roomHeight < MIN_ROOM || roomWidth < MIN_ROOM) return null
  if (!Number.isFinite(contentHeight) || !Number.isFinite(contentWidth)) return null
  if (contentHeight < MIN_AVAILABLE || contentWidth < MIN_AVAILABLE) return null

  // ⭐ 可用高度 = 内容盒 - 场景上缘 - 场景下边距 - 余量。
  //   · 场景上缘**已经**含了页头与公告板占掉的高度 (含它们的 margin-bottom);
  //   · 场景下边距是页面里最后一段空白 —— 少算它, 页面就会多出一截滚动条。
  const availH = contentHeight - sceneTop - sceneMarginBottom - slack
  const availW = contentWidth - slack
  if (availH < MIN_AVAILABLE || availW < MIN_AVAILABLE) return null

  // 只缩不放: 放大到 1 以上会让场景失真。
  const scale = Math.min(1, availH / roomHeight, availW / roomWidth)
  // ⭐ 占位高度**向上取整**: 必须 ≥ 画出来的高度 (房间自然高度 × 系数),
  //   否则缩放后的房间会被占位裁掉一截。
  const height = Math.ceil(roomHeight * scale)
  return { scale, height }
}

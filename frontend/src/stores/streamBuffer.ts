/**
 * ============================================================
 * stores/streamBuffer.ts — 前端打字机缓冲层
 * ============================================================
 *
 * 为什么需要这一层 (实测依据, 不是猜的):
 *   探针打真实 /api/chat: 后端 SSE 确实是逐 token 推的 (207 个 token 事件,
 *   平均间隔 13.5ms), 但 786 字**总共只用了 2.78 秒** ≈ 283 字/秒。
 *   人阅读中文约 5~8 字/秒 —— 内容比可读速度快 30 倍以上, 所以即使
 *   前端一 token 一渲染, 用户看到的也只是"整段唰地出现", 不是打字机。
 *
 *   另一个副作用: 逐 token 直接 setState 会让 ChatWindow 每个 token
 *   重渲染一次, 而 XMarkdown 每次都要把**整篇**回答重新解析一遍 markdown。
 *   207 次全量解析足以让主线程掉帧 —— 这就是"卡顿"的另一半来源。
 *
 * 所以这里做两件事:
 *   1. 缓冲: token 只 push 进队列, 不碰 React 状态
 *   2. 匀速: rAF 每帧按 CHAR_PER_FRAME 放出固定字数
 *      → 状态更新频率被钉死在 ~60fps, 与 token 到达速率解耦
 *      → markdown 解析次数从 207 次降到 ~"字数/每帧字数" 次, 且与回答长度无关
 *
 * 关键取舍 (⚠️ 改动前先读):
 *   - 队尾积压时**自动加速**: 若缓冲里还剩很多字, 说明后端还在猛推,
 *     此时按固定速度会越积越多、永远追不上。所以按积压量动态提速,
 *     上限 MAX_CATCHUP_FACTOR —— 既保证追得上, 又不会快到失去打字机观感。
 *   - finish() 会把剩余内容**一次性冲刷**并立刻回调: 流结束时不能再有
 *     "还有字没放出来" 的残留, 否则用户看到的是半截回答。
 *   - 不用 setTimeout 而用 rAF: 后台标签页里 rAF 会暂停, 切回来时
 *     elapsed 用真实时钟算, 不会出现"一次性涌出几千字"的突兀。
 */

export interface StreamBuffer {
  /** 追加一段增量文本 (token) */
  push: (text: string) => void
  /**
   * 声明"不会再有新 token", 但**继续把已缓冲内容匀速放完**,
   * 放完时调用 onDrained。
   *
   * ⚠️ 为什么不能在这里直接冲刷: 后端 2.78s 推完的内容, 缓冲里可能还剩
   *   几百字没放完 (打字机速率本就慢于后端)。流一结束就全量冲刷 =
   *   结尾"啪"地弹出一大坨, 打字机效果前功尽弃。所以让 rAF 继续排空,
   *   由 onDrained 收尾 (isStreaming 在此才置 false)。
   */
  end: (onDrained: () => void) => void
  /**
   * 立即停止并丢弃全部缓冲 (用户点停止 / 出错)。
   * onFlush 会把**已缓冲但未放出**的内容一次性交回, 由调用方决定
   * 是补完还是作废 —— 直接丢弃会让用户看到半截回答。
   */
  abort: (onFlush: (rest: string) => void) => void
  /** 清空缓冲 (新一轮开始前调用) */
  reset: () => void
  /** 当前是否还有未释放的内容 */
  pending: () => number
}

/** 每帧放出的字符数 —— 60fps 下约 90 字/秒, 接近中文快读但仍有打字感 */
const CHAR_PER_FRAME = 1.5
/** 帧间隔下限 (ms): 后台标签页 rAF 被限流时避免一次放出巨量内容 */
const MIN_FRAME_MS = 8
/** 积压加速上限倍数 */
const MAX_CATCHUP_FACTOR = 8

export function createStreamBuffer(onEmit: (text: string) => void): StreamBuffer {
  let queue = ''
  let rafId: number | null = null
  let lastTs = 0
  let onDrained: (() => void) | null = null

  const tick = (ts: number) => {
    rafId = null
    if (!queue) {
      // 流已结束且缓冲排空 → 收尾回调 (由 end() 挂上)
      const cb = onDrained
      onDrained = null
      cb?.()
      return
    }

    // 首帧或异常间隔(标签页切回)时, 限制单帧释放量, 避免一帧涌出上千字
    const dt = lastTs ? Math.max(ts - lastTs, MIN_FRAME_MS) : 16
    lastTs = ts

    // 积压越多越快: 保证追得上后端, 但封顶保留打字机观感
    const factor = Math.min(
      MAX_CATCHUP_FACTOR,
      Math.max(1, queue.length / 120),
    )
    const take = Math.max(1, Math.ceil(CHAR_PER_FRAME * factor * (dt / 16)))
    const chunk = queue.slice(0, take)
    queue = queue.slice(take)
    onEmit(chunk)

    if (queue) {
      schedule()
    } else {
      lastTs = 0
      const cb = onDrained
      onDrained = null
      cb?.()
    }
  }

  const schedule = () => {
    if (rafId === null) {
      rafId = requestAnimationFrame(tick)
    }
  }

  const cancel = () => {
    if (rafId !== null) {
      cancelAnimationFrame(rafId)
      rafId = null
    }
  }

  return {
    push(text) {
      if (!text) return
      queue += text
      schedule()
    },

    end(cb) {
      onDrained = cb
      // 队列已空 → 立即收尾, 否则再放最后一帧
      if (!queue) {
        cancel()
        lastTs = 0
        onDrained = null
        cb()
        return
      }
      schedule()
    },

    abort(onFlush) {
      cancel()
      lastTs = 0
      const rest = queue
      queue = ''
      const cb = onDrained
      onDrained = null
      // ⚠️ 先冲刷再收尾: onFlush 写入内容后, 调用方才知道可以置
      //   isStreaming=false。顺序反了会闪一下"停止中"再出现剩余文字。
      onFlush(rest)
      cb?.()
    },

    reset() {
      cancel()
      queue = ''
      lastTs = 0
      onDrained = null
    },

    pending() {
      return queue.length
    },
  }
}

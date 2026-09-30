/**
 * streamBuffer.test.ts — 打字机缓冲层
 *
 * 锁定的契约 (每条都对应一个真实踩过的坑):
 *   1. push 不直接吐字, 由 rAF 匀速放出 —— 这是"打字机效果"的全部来源
 *   2. end() 不会丢弃缓冲, 继续放完再回调 onDrained
 *      (流结束 ≠ 停手; 直接冲刷会让结尾"啪"地弹出一大坨)
 *   3. abort() 把残留交回调用方, 不静默吞掉 (否则用户看到半截回答)
 *   4. 帧间隔被限制, 标签页切回时不会一帧涌出上千字
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { createStreamBuffer } from '../src/stores/streamBuffer'

/** 可控的 rAF 队列: 手动逐帧推进, 让测试不依赖真实时钟 */
let frames: Array<(ts: number) => void> = []
let now = 0

beforeEach(() => {
  frames = []
  now = 0
  vi.stubGlobal('requestAnimationFrame', (cb: (ts: number) => void) => {
    frames.push(cb)
    return frames.length
  })
  vi.stubGlobal('cancelAnimationFrame', () => {})
})

afterEach(() => {
  vi.unstubAllGlobals()
})

/** 推进 n 帧, 每帧 16ms */
function step(n = 1) {
  for (let i = 0; i < n; i++) {
    const cb = frames.shift()
    if (!cb) break
    now += 16
    cb(now)
  }
}

describe('streamBuffer · 打字机匀速输出', () => {
  it('push 后不立即吐字 (rAF 之前没有任何输出)', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('你好')
    expect(emit).not.toHaveBeenCalled()
  })

  it('rAF 逐帧推进, 每次只放少量字符 (而不是一次全出)', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('一'.repeat(100))

    step(1)
    expect(emit).toHaveBeenCalledTimes(1)
    // 首帧绝不会把 100 字全放完 —— 这正是"打字机"与"整段出现"的分界
    expect(emit.mock.calls[0][0].length).toBeLessThan(100)

    const firstBatch = emit.mock.calls[0][0].length
    step(1)
    expect(emit.mock.calls[1][0].length).toBeLessThanOrEqual(firstBatch + 2)
  })

  it('内容最终完整无损地释放出来 (顺序与内容都一致)', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    const src = '工单提交流程：1. 填写表单 2. 提交审批 3. 等待响应。'
    buf.push(src)

    for (let i = 0; i < 500 && buf.pending() > 0; i++) step(1)

    expect(buf.pending()).toBe(0)
    expect(emit.mock.calls.map((c) => c[0]).join('')).toBe(src)
  })

  it('积压越多单帧放得越多 (能追得上后端), 但不超过 8 倍封顶', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('字'.repeat(20000))

    step(1)
    const bigBatch = emit.mock.calls[0][0].length

    // 封顶 8 倍 × 1.5 字/帧 = 12 字/帧, 不应因积压而失控
    expect(bigBatch).toBeLessThanOrEqual(12)
    expect(bigBatch).toBeGreaterThan(1)
  })

  it('标签页切回(帧间隔极大)时单帧释放量仍受限', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('字'.repeat(5000))

    // 模拟 10 秒后的一次 rAF
    const cb = frames.shift()!
    now += 10000
    cb(now)

    expect(emit.mock.calls[0][0].length).toBeLessThanOrEqual(12)
  })
})

describe('streamBuffer · 收尾语义', () => {
  it('⭐ end() 不丢内容: 继续放完缓冲后才回调 onDrained', () => {
    const emit = vi.fn()
    const drained = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('一'.repeat(60))
    step(3)

    expect(buf.pending()).toBeGreaterThan(0)
    buf.end(drained)

    // 关键: end 之后内容还在放, 不是立刻清空
    expect(drained).not.toHaveBeenCalled()

    for (let i = 0; i < 500 && buf.pending() > 0; i++) step(1)
    expect(drained).toHaveBeenCalledTimes(1)
    expect(buf.pending()).toBe(0)
  })

  it('end() 时缓冲已空 → 立即回调 (不空等一帧)', () => {
    const emit = vi.fn()
    const drained = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.end(drained)
    expect(drained).toHaveBeenCalledTimes(1)
  })

  it('⭐ abort() 把残留交回调用方, 不静默吞掉', () => {
    const emit = vi.fn()
    const onFlush = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('一'.repeat(50))
    step(2)

    buf.abort(onFlush)

    const flushed = onFlush.mock.calls[0][0] as string
    expect(flushed.length).toBeGreaterThan(0)
    expect(flushed.length + emit.mock.calls.map((c) => c[0]).join('').length).toBe(50)
    expect(buf.pending()).toBe(0)
  })

  it('abort() 会一并触发 onDrained (调用方据此收尾)', () => {
    const buf = createStreamBuffer(vi.fn())
    const drained = vi.fn()
    buf.push('一些内容')
    buf.abort(vi.fn())
    // end 未挂 onDrained 时不应凭空回调
    expect(drained).not.toHaveBeenCalled()

    const buf2 = createStreamBuffer(vi.fn())
    const drained2 = vi.fn()
    buf2.push('一些内容')
    buf2.end(drained2)
    buf2.abort(vi.fn())
    expect(drained2).toHaveBeenCalledTimes(1)
  })

  it('reset() 清空缓冲且不再有任何输出', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('不该出现的内容')
    buf.reset()

    expect(buf.pending()).toBe(0)
    step(3)
    expect(emit).not.toHaveBeenCalled()
  })

  it('空字符串 push 是 no-op', () => {
    const emit = vi.fn()
    const buf = createStreamBuffer(emit)
    buf.push('')
    step(2)
    expect(emit).not.toHaveBeenCalled()
  })
})

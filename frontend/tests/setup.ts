import '@testing-library/jest-dom/vitest'
import { configure } from '@testing-library/dom'
import { vi } from 'vitest'

// ⭐⭐ 2026-10-31 批次 8-S: 全量并行下的**等待预算**在本机不够用。
//
//   实测: 全量 `vitest run` 连续两轮, 红的是**不同的用例**
//   (第 1 轮 conversationSearch「Test timed out in 5000ms」
//    / 第 2 轮 entryOutcome「Unable to find an element with the text /已交办给/」)
//   ⇒ 红的用例在**换人** ⇒ 是**机器内存压力下的抖动**, 不是产品回归
//   (与 AGENTS.md 记的浏览器级同款判据: 失败形态是超时、且轮次之间换人)。
//
//   ⭐ 两个预算是**不同**的机制, 缺一不可:
//   · vitest 的 `testTimeout` (默认 5s) —— 卡**整条用例**的时长;
//   · testing-library 的 `asyncUtilTimeout` (默认 1s) —— 卡 `findBy*`/`waitFor`
//     等一个元素出现的时长; ⭐ **它更紧**, 而且**不会**随 `testTimeout` 一起放宽
//     ⇒ 只放宽 vitest 那一个, 上面第 2 轮那种红法照样会发生。
//
//   ⚠️ 这两个预算只影响"**等多久判失败**", **不影响断言本身**:
//     元素真的不出现时仍然会红(只是晚几秒) ⇒ **不会把失败变成通过**。
//   ⇒ 纪律同 displayNames / entryOutcome / rolePermissions 那三份:
//     这里放在**全局**是因为红的用例会在**不同文件**之间漂
//     (只放宽一份 ⇒ 下一轮漂到别的文件, 照样红);
//     单文件仍可用 `vi.setConfig({ testTimeout: ... })` 覆盖成更大的值。
vi.setConfig({ testTimeout: 20_000 })
configure({ asyncUtilTimeout: 10_000 })

// ⭐ jsdom 不实现 matchMedia。antd 的 ResponsiveObserver (Grid/Row/描述列表
//   等响应式组件) 在挂载时会 subscribe 它 —— @ant-design/x 的组件
//   (ThoughtChain/Bubble) 回迁后把这条依赖链拖进了组件测试。
//   stub 成"永不命中断点": 组件测试只关心行为, 不关心响应式布局。
if (typeof window !== 'undefined' && !window.matchMedia) {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {}, // deprecated API, antd 兼容层仍会调用
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia
}

// ⭐ 同因: ThoughtChainNode (rc-util 的 useResizeObserver) 挂载时订阅
//   ResizeObserver, jsdom 没有。stub 成立即回调一次的空观察器足够
//   组件测试运行 —— 观察行为本身不是被测对象。
if (typeof window !== 'undefined') {
  // ⚠️ 8-J 类型检查: 必须走一个**带可选属性**的局部别名 ——
  //   直接在 window 上做 `'ResizeObserver' in window`, TS 的 `in` 收窄
  //   会把 window 收成 `never` ⇒ 连赋值都报错。
  const w = window as Window & { ResizeObserver?: unknown }
  if (!('ResizeObserver' in w)) {
    class ResizeObserverStub {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    w.ResizeObserver = ResizeObserverStub
  }
}

import '@testing-library/jest-dom/vitest'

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
if (typeof window !== 'undefined' && !('ResizeObserver' in window)) {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  window.ResizeObserver = ResizeObserverStub as unknown as typeof window.ResizeObserver
}

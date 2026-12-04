import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      // antd 内部用 directory import, vite 测试模式不支持, 重定向到子模块
      { find: 'antd/es/version', replacement: 'antd/es/version/index.js' },
      { find: 'antd/es/theme/useToken.js', replacement: 'antd/es/theme/useToken/index.js' },
      // ⭐ @ant-design/x 被 inline (见 test.server.deps.inline) 后, 它对
      //   antd/es 子路径的 import ('antd/es/theme/useToken' 等无扩展名形式)
      //   仍会被 externalize → Node 原生 ESM 加载 → extensionless 相对引用
      //   直接拒绝。整体重定向到 antd/lib (CJS build): externalized 后走
      //   require(), CJS 的解析规则没有这个限制。
      //   ⚠️ 必须放在上面两条具体 alias 之后 (vite alias 按序命中)。
      { find: /^antd(\/es)?(\/.+)$/, replacement: 'antd/lib$2' },
    ],
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./tests/setup.ts'],
    include: ['tests/**/*.test.{ts,tsx}'],
    // ⭐ @ant-design/x 必须走 optimizer 预打包 (esbuild), 它的
    //   es/theme/useToken.js import 'antd/es/theme/useToken' (无扩展名)
    //   → antd/es/theme/useToken.js → 'antd/es/version' (directory import),
    //   Node 原生 ESM 直接拒绝。web 模式 (jsdom) 下 server.deps.inline 不
    //   生效, 必须 optimizer.include —— 预打包后 extensionless 解析交给
    //   esbuild, 不再经过 Node 的严格 ESM 解析。不配置的后果: 任何顶层
    //   import X 组件的组件测试全部起不来 (Bubble.List / ThoughtChain /
    //   Conversations 回迁后正是这个形态)。
    deps: {
      optimizer: {
        web: {
          enabled: true,
          include: ['@ant-design/x'],
        },
      },
    },
  },
})

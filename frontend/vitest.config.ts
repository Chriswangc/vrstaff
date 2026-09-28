import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      // antd 内部用 directory import, vite 测试模式不支持, 重定向到 version 子模块
      { find: 'antd/es/version', replacement: 'antd/es/version/index.js' },
      { find: 'antd/es/theme/useToken.js', replacement: 'antd/es/theme/useToken/index.js' },
    ],
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./tests/setup.ts'],
    include: ['tests/**/*.test.{ts,tsx}'],
  },
})

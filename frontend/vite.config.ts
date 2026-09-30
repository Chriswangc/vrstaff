import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:18000',
        changeOrigin: true,
        // ⭐ SSE 真流式的必要条件: 代理不得缓冲响应体。
        // http-proxy 默认会攒够一块再发给浏览器, 于是后端明明逐 token 推,
        // 前端却是隔几秒"啪"地收到一大坨 —— 表现为"先卡一下, 然后整段出现",
        // 完全没有打字机效果。这三行关掉的是 http-proxy 的压缩与缓冲。
        configure: (proxy) => {
          proxy.on('proxyReq', (proxyReq) => {
            proxyReq.setHeader('Accept-Encoding', 'identity')
          })
          proxy.on('proxyRes', (proxyRes) => {
            // 不做任何变换, 并显式要求下游立即刷出
            delete proxyRes.headers['content-encoding']
            delete proxyRes.headers['content-length']
          })
        },
      },
    },
  },
})
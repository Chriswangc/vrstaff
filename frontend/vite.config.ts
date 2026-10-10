import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        // ⭐ 供应商分包: 此前整个应用打成单包 ~3.7MB (gzip 1.1MB), 业务代码每次
        //   发版都连带 react/antd 一起重新下载。拆成稳定 vendor 块后, 业务改动
        //   只失效 index 块, antd/react 块命中浏览器长缓存; 多块还能并行加载。
        //   注意 @ant-design/charts 故意不在这里分配 —— 它只被懒加载的
        //   DashboardView 引用 (App.tsx), 留给 Rollup 自动并入异步块。
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          if (/[\\/]node_modules[\\/](react|react-dom|scheduler|zustand)[\\/]/.test(id)) {
            return 'vendor-react'
          }
          if (
            /[\\/]node_modules[\\/](antd|dayjs|@rc-component|rc-[a-z-]+)[\\/]/.test(id) ||
            /[\\/]node_modules[\\/]@ant-design[\\/](icons|cssinjs|style)[\\/]/.test(id)
          ) {
            return 'vendor-antd'
          }
          if (/[\\/]node_modules[\\/]@ant-design[\\/](x|x-markdown)[\\/]/.test(id)) {
            return 'vendor-chatui'
          }
          return undefined
        },
      },
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        // ⭐ 代理目标可用 env 覆盖 (E2E 用): 默认 18000 是开发端口, 而
        //   浏览器级回归必须打**自己的**后端子进程 —— 否则"前端到底连了谁"
        //   又变成那个致命问题(AGENTS.md 排查线索: 连续几轮验证全打在
        //   另一个端口的旧进程上, 修复完全没生效)。
        //   本地开发不设该 env, 行为与从前完全一致。
        target: process.env.VITE_E2E_BACKEND || 'http://localhost:18000',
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
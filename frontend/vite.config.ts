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
    // ⚠️ 端口**可配置**，唯一真相源是环境变量 FRONTEND_PORT（start.sh 用同一个）。
    //   默认 3100 而不是 3000：**3000 落在 Windows 的排除端口区间**里
    //   （Docker Desktop / HNS 保留 2942-3041，IPv4 与 IPv6 都占）
    //   ⇒ bind 直接报 "EACCES: permission denied ::1:3000"
    //   ⇒ Vite 起不来 ⇒ start.sh 在前端这一步 exit 1（2026-11-24 实测）。
    //   可用 FRONTEND_PORT=xxxx 覆盖（改完记得同步后端 CORS 白名单）。
    // ⚠️ strictPort：端口被占时**直接失败**，不要静默挪到下一个端口 ——
    //   静默挪端口会让用户按提示的 URL 访问到别处，正是"验证对象错了"那类事故。
    port: Number(process.env.FRONTEND_PORT || 3100),
    strictPort: true,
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
          // ⚠️⚠️ 必须监听 'error' (2026-10-21 补):
          //   http-proxy 的 'error' 是 EventEmitter 的 **error 事件** ——
          //   没有监听器时, Node 把它当成**未捕获异常**抛出去, **整个 dev
          //   server 进程当场死亡**。
          //   症状极具欺骗性:
          //     · 页面还开着(已经渲染出来的 DOM 照样能点、能交互)
          //     · 但所有后续请求一律 ERR_CONNECTION_REFUSED
          //     · 进程不退出、也不在系统事件日志里留下崩溃记录
          //   于是在浏览器级回归里表现为"第 6 条用例之后前端突然没了",
          //   而后端日志里那条请求**根本没到**(uvicorn 的访问日志是响应
          //   完成时才写的)—— 两条线索都指向"没人发过这个请求", 真正
          //   的答案是"代理先崩了, 请求被掐死在半路"。
          //   实测修法: 接住 error, 记一条警告, 回 502, **进程继续活着**。
          proxy.on('error', (err, _req, res) => {
            console.warn('[vite-proxy] 代理错误(已兜住, dev server 不会因此退出):', err?.message)
            try {
              if (res && !res.headersSent) {
                res.writeHead(502, { 'Content-Type': 'application/json' })
                res.end(JSON.stringify({ detail: `proxy error: ${err?.message ?? 'unknown'}` }))
              }
            } catch {
              // 响应已经断了就算了 —— 关键是别让异常冒出去
            }
          })
        },
      },
    },
  },
})
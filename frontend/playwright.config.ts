/**
 * ============================================================
 * Playwright 配置 — 浏览器级回归 (路线图 §7 第 3 项)
 * ============================================================
 *
 * 为什么要有这一层:
 *   backend/tests_e2e/ 用**真实 uvicorn 进程 + 真实 HTTP** 验 API 与 SSE,
 *   但**从不经过浏览器** —— 前端组件树(vite → antd → @ant-design/x)
 *   完全不在环。而 AGENTS.md §D 记录的身份漂移事故, 恰恰发生在
 *   "打开员工工作台, 空态欢迎语说别家领域的话" 这条**只有渲染后才可见**的
 *   路径上: 纯函数测绿、API 测绿, 用户照样看到错的东西。
 *
 *   本套件守的正是那一层: 真实浏览器 + 真实后端, 走登录 → 名册 →
 *   员工工作台的完整用户路径。
 *
 * ⭐ 隔离纪律与 backend/tests_e2e 相同 —— 起自己的后端子进程,
 *   绝不连开发用的 18000 (本项目发生过"验证打在旧进程上"的事故,
 *   见 AGENTS.md 排查线索)。数据指向临时目录, 绝不碰生产库。
 *
 * 运行方式:
 *   cd frontend && npx playwright test              # 浏览器级回归
 *   npx playwright test --headed                    # 看着它跑(排障用)
 *   npx playwright test --ui                        # 交互式
 *
 * ⚠️ 需要真实后端: globalSetup 会自己拉起 uvicorn 子进程(见下方
 *   E2E_SERVER_URL 约定), 不依赖 ./start.sh。
 * ============================================================
 */

import { defineConfig, devices } from '@playwright/test'

/** 被测后端的地址。globalSetup 已把子进程起在这里(默认随机端口由脚本决定)。 */
const BACKEND_URL = process.env.E2E_BACKEND_URL || 'http://127.0.0.1:18999'
/** 前端 dev server。webServer 会自动起 vite。 */
const FRONTEND_PORT = Number(process.env.E2E_FRONTEND_PORT || 13100)
/**
 * ⭐ 用 localhost 而不是 127.0.0.1 —— 这是踩过的坑:
 *   vite 默认只监听 **localhost**(Windows 上解析成 IPv6 ::1), 不绑 127.0.0.1。
 *   于是 Playwright 的 webServer 健康检查(url 指向 127.0.0.1)永远连不上,
 *   报 "Timed out waiting 120000ms from config.webServer" —— 而 vite 其实
 *   早已 "ready in 865ms"。症状完全指错方向(看起来像 vite 起不来)。
 *   同族于 AGENTS.md 记的"验证打在错误的地址上"。
 */
const FRONTEND_URL = `http://localhost:${FRONTEND_PORT}`

export default defineConfig({
  testDir: './e2e',
  // ⭐ 串行: 这些用例共享同一个后端子进程与同一份数据(建任务/审批等),
  //   并行会互相污染 (与 backend/tests_e2e 的"用例间零共享状态"同一哲学,
  //   但这里连进程都是同一个, 所以只能串行)。
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : [['list']],
  timeout: 60_000,
  expect: { timeout: 10_000 },

  use: {
    baseURL: FRONTEND_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
  },

  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],

  /** 只起前端; 后端由 globalSetup 负责(需要能起 Python 进程, 不只是 node)。 */
  webServer: {
    command: `npx vite --port ${FRONTEND_PORT} --strictPort`,
    url: FRONTEND_URL,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: {
      // ⭐ vite 代理默认指向 18000(开发端口)。这里改指 E2E 自己的后端,
      //   避免"前端连的是谁的"这个本项目最致命的问题 —— 经浏览器真实路径
      //   (localhost:13100/api) 打过去, 代理转发到 E2E 后端。
      VITE_E2E_BACKEND: BACKEND_URL,
    },
  },

  /**
   * ⭐ 先起隔离后端, 再起前端。
   *   globalSetup 里起真实 uvicorn 子进程 + 假 LLM, 数据全在临时目录;
   *   绝不连开发用的 18000(AGENTS.md 排查线索: 连续几轮验证全打在
   *   另一个端口的旧进程上, 修复完全没生效)。
   */
  globalSetup: './e2e/globalSetup.ts',
  globalTeardown: './e2e/globalSetup.ts',
})
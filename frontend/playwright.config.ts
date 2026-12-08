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

/**
 * 后端地址 —— 端口来源与 globalSetup **完全一致** (2026-10-19 修)。
 *
 * ⚠️ 为什么这里必须自己算一遍, 不能只靠 globalSetup 写 env:
 *   Playwright 启动 webServer(vite) 与 globalSetup 的**先后顺序是 webServer 在前**
 *   (实测: 把这里的 env 删掉后, vite 代理一直 ECONNREFUSED, 因为它启动时
 *   读到的 VITE_E2E_BACKEND 还是空的, 回落到了默认的 18000)。
 *   所以 vite 启动那一刻, globalSetup 还没跑, 端口只能由**同一个环境变量**
 *   推导出来。两边都读 process.env.E2E_BACKEND_PORT, 于是天然一致。
 *
 * ⚠️ 原来的写法是硬编码 'http://127.0.0.1:18999', 而 globalSetup 读
 *   E2E_BACKEND_PORT —— 两者不一致时"后端起来了、前端却代理到别的端口",
 *   症状极具欺骗性: 登录能过, 凡是等数据的用例全红, 页面无任何报错。
 *   两个端口默认值写在两个文件里 = 本项目反复踩过的"第二真相源"。
 */
const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT || 18999)
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`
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
    // ⭐ 直接调 vite 的 bin, 不用 npx:
    //   npx 会先做一次"包在不在"的解析, 多一层进程包装 —— 而这一层包装
    //   正是"Playwright 杀掉了 webServer 却在日志里什么都看不到"的来源。
    //   直接 node <path> 只有一层, 退出码与 stderr 都能原样带出来。
    //
    // ⭐⭐ 2026-12-08 改走**启动器壳**（scripts/dev/e2e-frontend-server.mjs）:
    //   本地默认的 `reuseExistingServer: true` 会「端口上有东西就直接用」⇒
    //   上一轮剩下的**孤儿 vite** 会被下一轮复用, 随后它被上一轮的清理杀掉
    //   ⇒ **本轮没有前端** ⇒ 整轮用例卡在页面加载上, 一条断言都没跑。
    //   ⚠️ 这正是本项目最怕的「验证打在了别人的服务上」那一族。
    //   ⇒ 壳里先**清场**（杀掉占用 E2E 前端端口的陈旧进程）再起自己的 vite;
    //   并且 `reuseExistingServer` 必须改成 **false** —— 否则端口被占时
    //   Playwright **根本不会执行这条命令**, 清场逻辑也就不会被触发。
    command: `node scripts/dev/e2e-frontend-server.mjs`,
    url: FRONTEND_URL,
    reuseExistingServer: false,
    timeout: 120_000,
    // ⚠️⚠️ 必须把 vite 的输出接到测试输出上 (2026-10-21 补):
    //   Playwright 的 webServer 默认 `stdout: 'ignore'` —— vite 启动失败、
    //   代理报错、依赖预构建报错, **全部被丢掉**, 只留下"连接被拒绝"。
    //   实测代价: 一整轮浏览器级回归 45 条用例连锁红, 而根因只有一行
    //   vite 的 stderr 能看见。看不见的那一行, 就是全部的根因。
    stdout: 'pipe',
    stderr: 'pipe',
    env: {
      // ⭐ vite 代理默认指向 18000(开发端口)。这里改指 E2E 自己的后端,
      //   避免"前端连的是谁的"这个本项目最致命的问题 —— 经浏览器真实路径
      //   (localhost:13100/api) 打过去, 代理转发到 E2E 后端。
      //   ⚠️ 端口必须与 globalSetup 一致(同一个 E2E_BACKEND_PORT 推导),
      //   否则前端会代理到另一个端口 —— 见上面 BACKEND_URL 的注释。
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
  // ⚠️ 必须与 globalSetup **分开一个文件**(2026-10-19 修):
  //   两者写在一起时, Playwright 在清理阶段会挑中该文件的 default 导出(= setup)
  //   执行, 于是 setup 被跑第二遍, 撞上自己刚起的后端端口, 报一条
  //   "1 error was not a part of any test" 的无主错误。详见 e2e/globalTeardown.ts。
  globalTeardown: './e2e/globalTeardown.ts',
})
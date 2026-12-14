/**
 * ============================================================
 * shoot-views.mjs — 逐视图截图 (浅/深双主题的视觉核验工具)
 * ============================================================
 *
 * ⭐ 为什么需要它: 主题的**渲染缺陷**单测与类型检查都看不见 ——
 *   "轴与条对不上"、"标签压在条上"、"兜底头像像坏图"、"色板用回内置配色",
 *   这些只有把每个视图**渲染出来看一眼**才会暴露。
 *   2026-10-21 那轮浅色迁移就是靠它揪出四个渲染缺陷的(见 CHANGELOG)。
 *   2026-10-26 品牌双主题: 每个视图拍**浅色 + 深色**两张 (dark 轮在进入
 *   页面前把 localStorage['vrstaff_theme'] 写成 'dark', 与 index.html
 *   首帧脚本同 key —— 模拟"刷新后仍在深色"的真实路径)。
 *
 * 用法:
 *   # 凭据从环境变量来 —— **不硬编码**(硬编码凭据是安全扫描红线)
 *   SHOT_PASS=<你的密码> node scripts/shoot-views.mjs http://localhost:13200
 *
 *   # 或者用 E2E 那套会话期凭据(backend/.env 的 ADMIN_SEED_PASSWORD)
 *   $env:SHOT_PASS = (Get-Content ..\backend\.env | Select-String 'ADMIN_SEED_PASSWORD').ToString().Split('=')[1]
 *
 * 参数:
 *   node scripts/shoot-views.mjs [baseUrl] [outDir]
 *   默认 baseUrl = http://localhost:13200, outDir = .theme-shots
 *   SHOT_ONLY=dashboard —— 只拍指定视图(重拍用, 免整轮几分钟)
 *
 * 产物:
 *   <outDir>/light-<view>.png / dark-<view>.png   每视图 × 两主题
 *   控制台输出每个视图新增的 console error 数(应为 0)
 *
 * ⚠️ 2026-12-15 知识库模式布局调整:
 *   知识库左栏 = 「会话」分组 (对话管理: 新建/搜索/历史列表) + 底部「设置」。
 *   默认主画布是知识问答 (chat), 左栏没有「标准 RAG 知识库」静态导航项。
 *   文档与图谱 / 本体 / 检索配置 / 拓展 / 管理从设置页进入;
 *   虚拟员工是并列模块 (顶部模块切换), 保留自己的左栏分组。
 */

import { chromium } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

const BASE = process.argv[2] || 'http://localhost:13200'
const OUT = resolve(process.argv[3] || '.theme-shots')
const USER = process.env.SHOT_USER || 'admin'
const PASS = process.env.SHOT_PASS || ''

if (!PASS) {
  console.error(
    '缺少 SHOT_PASS 环境变量。\n' +
      '  这个工具**不硬编码凭据**(安全扫描红线): 请用\n' +
      '    $env:SHOT_PASS = "<密码>"; node scripts/shoot-views.mjs',
  )
  process.exit(2)
}

mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch()
const ctx = await browser.newContext({
  viewport: { width: 1600, height: 1000 },
  deviceScaleFactor: 1,
  locale: 'zh-CN',
})
const page = await ctx.newPage()

const consoleErrors = []
page.on('console', (m) => {
  if (m.type() === 'error') consoleErrors.push(`[${m.location().url}] ${m.text()}`)
})
page.on('pageerror', (e) => consoleErrors.push(`[pageerror] ${e.message}`))

// ── 1) 登录: 走真实 API, 再把会话写进 localStorage ─────────────────────
await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' })
const login = await page.evaluate(
  async ({ u, p }) => {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: u, password: p }),
    })
    const text = await res.text()
    if (!res.ok) return { ok: false, status: res.status, body: text.slice(0, 300) }
    const d = JSON.parse(text)
    localStorage.setItem('vrstaff_access_token', d.access_token)
    localStorage.setItem('vrstaff_refresh_token', d.refresh_token)
    localStorage.setItem('vrstaff_user', JSON.stringify(d.user))
    return { ok: true, mustChangePassword: !!d.must_change_password, roles: d.user?.roles }
  },
  { u: USER, p: PASS },
)
console.log('LOGIN:', JSON.stringify(login))
if (!login.ok) {
  await browser.close()
  process.exit(1)
}

// ── 2) 拿一个员工 id (员工工作台视图要) ─────────────────────────────────
const empId = await page.evaluate(async () => {
  const token = localStorage.getItem('vrstaff_access_token')
  const res = await fetch('/api/employees', { headers: { Authorization: `Bearer ${token}` } })
  const d = await res.json()
  const list = d.employees || d.data || []
  return list[0]?.employee_id ?? null
})
console.log('EMPLOYEE:', empId)

/**
 * ⭐ 2026-12-15 布局调整后的导航钩子:
 *   知识库与虚拟员工是并列的两个大模块, 左栏顶部模块切换器可切换。
 *   知识库模式左栏 = 「会话」分组 (对话管理) + 底部「设置」(rail-settings),
 *   知识库侧其余入口在设置页里; 虚拟员工保留自己的左栏导航分组。
 */
async function gotoModule(module) {
  await page.getByTestId(`module-switch-${module}`).click({ timeout: 8000 })
  await page.getByTestId('module-rail').waitFor({ state: 'visible', timeout: 8000 })
  await page.waitForTimeout(300)
}

async function openSettings() {
  await gotoModule('knowledge')
  await page.getByTestId('rail-settings').click({ timeout: 8000 })
  await page.getByTestId('settings-page').waitFor({ state: 'visible', timeout: 8000 })
  await page.waitForTimeout(400)
}

async function gotoChat() {
  await gotoModule('knowledge')
  const input = page.getByPlaceholder('输入您的问题...')
  if (await input.isVisible().catch(() => false)) {
    await page.waitForTimeout(400)
    return
  }
  // 不在对话画布 (如设置页): 点第一条会话 (没有会话则点「新建会话」) 切回 chat
  const firstConv = page.locator('.module-rail .ant-conversations-item').first()
  if (await firstConv.count()) {
    await firstConv.click({ timeout: 8000 })
  } else {
    await page.locator('.module-rail').getByRole('button', { name: /新建会话/ }).click({ timeout: 8000 })
  }
  await input.waitFor({ state: 'visible', timeout: 8000 })
  await page.waitForTimeout(400)
}

/**
 * 每个视图的进入路径 —— 与页面入口**同一个按钮**, 不绕过 UI 直接改状态。
 * key = 截图名, value = 进入函数。
 */
const SHOTS = {
  // ---------- 标准 RAG 知识库 ----------
  chat: async () => {
    await gotoChat()
  },
  // ---------- 设置页加载的原有页面 ----------
  docs: async () => {
    await openSettings()
    await page.getByTestId('rail-document-manager').click({ timeout: 8000 })
  },
  graph: async () => {
    await openSettings()
    await page.getByTestId('rail-graph').click({ timeout: 8000 })
  },
  // ---------- 虚拟员工模块 (与知识库并列, 顶部切换) ----------
  office: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-office').click({ timeout: 8000 })
  },
  chief: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-chief').click({ timeout: 8000 })
  },
  employees: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-employees').click({ timeout: 8000 })
  },
  orchestration: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-view-orchestration').click({ timeout: 8000 })
  },
  approvals: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-view-approvals').click({ timeout: 8000 })
  },
  observability: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-view-observability').click({ timeout: 8000 })
  },
  // ---------- 深链 (画布不变, 只切页签) ----------
  tasks: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-view-orchestration').click({ timeout: 8000 })
    await page.getByText('任务台', { exact: true }).click({ timeout: 8000 })
  },
  dashboard: async () => {
    await gotoModule('workforce')
    await page.getByTestId('rail-view-observability').click({ timeout: 8000 })
    await page.getByText('运行大盘', { exact: true }).click({ timeout: 8000 })
  },
  // ---------- 系统 ----------
  extensions: async () => {
    await openSettings()
    await page.getByTestId('settings-entry-extensions').click({ timeout: 8000 })
  },
  workspace: async () => {
    await gotoModule('workforce')
    await page.getByTestId(`rail-employee-${empId}`).click({ timeout: 8000 })
  },
}

/** 截图清单: [文件名, 是否整页] */
const ALL_SHOTS = [
  ['chat', false],
  ['docs', false],
  ['graph', false],
  ['employees', false],
  ['orchestration', false],
  ['approvals', false],
  ['observability', false],
  ['extensions', false],
  ['chief', false],
  ['workspace', false],
  ['office', true],
  ['tasks', false],
  ['dashboard', false],
]

// ── 3) 逐视图截图 (单主题, 2026-10-29) ─────────────────────────────────
// ⭐ 上一轮是"浅/深双主题两轮": dark 轮靠 localStorage['vrstaff_theme'] 激活。
//   单主题化后**没有第二档** ⇒ 这一圈整个退场 —— 不是"少拍一轮",
//   是"再也没有另一个档需要核对"。
{
  const theme = 'light'
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)

  for (const [name, fullPage] of ALL_SHOTS) {
    if (name === 'workspace' && !empId) {
      console.log('SKIP workspace (没有目标)')
      continue
    }
    if (process.env.SHOT_ONLY && process.env.SHOT_ONLY !== name) continue
    const before = consoleErrors.length
    try {
      await SHOTS[name]()
      await page.waitForTimeout(2600) // 懒加载视图 / 图表动画 / G6 布局
      // ⭐ 骨架屏消失才截图: /api/dashboard/stats 聚合接口实测 ~4.4s,
      //   固定 2600ms 等不完 —— 拍到的全是 skeleton (2026-10-26 实测踩过)。
      //   无骨架屏的视图此等待零开销(元素不存在立即成功); 骨架屏 15s
      //   还不消失 = 真缺陷, 超时后照拍留证据。
      await page
        .waitForSelector('.ant-skeleton', { state: 'detached', timeout: 15000 })
        .catch(() => {})
      await page.screenshot({ path: resolve(OUT, `${theme}-${name}.png`), fullPage: !!fullPage })
      console.log(`OK   ${theme}-${name}  (新增 console error: ${consoleErrors.length - before})`)
    } catch (e) {
      console.log(`FAIL ${theme}-${name}: ${String(e).split('\n')[0]}`)
    }
  }
}

// ── 4) 虚拟办公室的抽屉态 (单主题轮已覆盖全貌; 抽屉单独拍一张) ──────────
try {
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  await gotoModule('workforce')
  await page.getByTestId('rail-office').click({ timeout: 8000 })
  await page.waitForTimeout(2200)
  const running = await page
    .locator('[data-work-state="running"]')
    .first()
    .getAttribute('data-testid')
  if (running) {
    await page.getByTestId(running).click({ timeout: 8000 })
    await page.waitForTimeout(1600)
    await page.screenshot({ path: resolve(OUT, 'light-office-drawer.png'), fullPage: false })
    console.log(`OK   light-office-drawer  (卡片 ${running})`)
  } else {
    console.log('SKIP office-drawer (没有 running 状态的工位卡)')
  }
} catch (e) {
  console.log(`FAIL office-drawer: ${String(e).split('\n')[0]}`)
}

// ── 5) 控制台错误汇总 ───────────────────────────────────────────────────
console.log('\n=== console errors (' + consoleErrors.length + ') ===')
for (const e of [...new Set(consoleErrors)].slice(0, 25)) console.log(e)

await browser.close()
console.log('\nSHOTS_DIR=' + OUT)

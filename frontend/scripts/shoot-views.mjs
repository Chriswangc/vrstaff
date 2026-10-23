/**
 * ============================================================
 * shoot-views.mjs — 逐视图截图 (浅色主题的视觉核验工具)
 * ============================================================
 *
 * ⭐ 为什么需要它: 浅色/暗色主题的**渲染缺陷**单测与类型检查都看不见 ——
 *   "轴与条对不上"、"标签压在条上"、"兜底头像像坏图"、"色板用回内置配色",
 *   这些只有把每个视图**渲染出来看一眼**才会暴露。
 *   2026-10-21 那轮浅色迁移就是靠它揪出四个渲染缺陷的(见 CHANGELOG)。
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
 *
 * 产物:
 *   <outDir>/<view>.png          每个视图一张
 *   控制台输出每个视图新增的 console error 数(应为 0)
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

await page.reload({ waitUntil: 'networkidle' })
await page.waitForTimeout(1200)

// ── 2) 拿一个员工 id (员工工作台视图要) ─────────────────────────────────
const empId = await page.evaluate(async () => {
  const token = localStorage.getItem('vrstaff_access_token')
  const res = await fetch('/api/employees', { headers: { Authorization: `Bearer ${token}` } })
  const d = await res.json()
  const list = d.employees || d.data || []
  return list[0]?.employee_id ?? null
})
console.log('EMPLOYEE:', empId)

// ── 3) 逐视图截图 ──────────────────────────────────────────────────────
// 导航钩子用 views.ts 里的 data-testid 约定(nav-<view>), 不靠文案 ——
// 文案会改, testid 是约定。
//
// ⭐ 第三列 = fullPage。办公室是**整间场景**(一屏放不下的高度),
//   viewport 截图会切掉半个房间 —— 那样核验的就不是"场景"了。
const SHOTS = [
  ['employees', 'nav-employees'],
  ['office', 'nav-office', true],
  ['workspace', empId ? `nav-employee-${empId}` : null],
  ['tasks', 'nav-tasks'],
  ['approvals', 'nav-approvals'],
  ['chat', 'nav-chat'],
  ['dashboard', 'nav-dashboard'],
  ['docs', 'nav-docs'],
  ['graph', 'nav-graph'],
  ['extensions', 'nav-extensions'],
  ['admin', 'nav-admin'],
]

for (const [name, testid, fullPage] of SHOTS) {
  if (!testid) {
    console.log(`SKIP ${name} (没有目标)`)
    continue
  }
  const before = consoleErrors.length
  try {
    await page.getByTestId(testid).click({ timeout: 8000 })
    await page.waitForTimeout(2600) // 等懒加载视图 / 图表动画 / G6 布局
    await page.screenshot({ path: resolve(OUT, `${name}.png`), fullPage: !!fullPage })
    console.log(`OK   ${name}  (新增 console error: ${consoleErrors.length - before})`)
  } catch (e) {
    console.log(`FAIL ${name}: ${String(e).split('\n')[0]}`)
  }
}

// ── 4) 虚拟办公室的抽屉态: 点工位卡开右侧抽屉 ────────────────────────────
// ⚠️ 这一步单独拍: 抽屉**只有点开才看得见**, 而上面的逐视图清单里
//   办公室那张是"卡阵全貌" —— 两张合起来才覆盖这个视图的两个状态。
//   点的是"当前有活"的那张卡(否则抽屉里全是"无进行中任务", 看不出信息量)。
try {
  // ⚠️ 必须先切回办公室视图: 上面的循环最后停在 admin 视图, 而办公室的
  //   卡阵是**按需挂载**的 —— 视图没切过去时 DOM 里根本没有那些卡片,
  //   定位器会一直等到超时(实测踩过)。
  await page.getByTestId('nav-office').click({ timeout: 8000 })
  await page.waitForTimeout(2200)
  const running = await page
    .locator('[data-work-state="running"]')
    .first()
    .getAttribute('data-testid')
  if (running) {
    await page.getByTestId(running).click({ timeout: 8000 })
    await page.waitForTimeout(1600)
    await page.screenshot({ path: resolve(OUT, 'office-drawer.png'), fullPage: false })
    console.log(`OK   office-drawer  (卡片 ${running})`)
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

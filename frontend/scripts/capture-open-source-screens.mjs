/**
 * 从正在运行的种子应用截取开源站点使用的真实产品界面。
 *
 * 用法：
 *   VRSTAFF_CAPTURE_USER=demo VRSTAFF_CAPTURE_PASSWORD=... \
 *   VRSTAFF_CAPTURE_URL=http://127.0.0.1:3100 \
 *   node scripts/capture-open-source-screens.mjs
 *
 * 账号只从环境读取，不写进脚本或截图。输出到 ../site/assets/screens。
 */

import { mkdir } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..')
const output = join(root, 'site', 'assets', 'screens')
const baseUrl = process.env.VRSTAFF_CAPTURE_URL || 'http://127.0.0.1:3100'
const username = process.env.VRSTAFF_CAPTURE_USER
const password = process.env.VRSTAFF_CAPTURE_PASSWORD

if (!username || !password) {
  throw new Error('缺少 VRSTAFF_CAPTURE_USER / VRSTAFF_CAPTURE_PASSWORD')
}

await mkdir(output, { recursive: true })
const browser = await chromium.launch({ headless: true })
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 1,
  colorScheme: 'light',
  reducedMotion: 'reduce',
  locale: 'zh-CN',
})
const page = await context.newPage()

async function settle() {
  await page.waitForLoadState('domcontentloaded')
  await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => {})
  await page.waitForTimeout(500)
}

async function capture(name, path, readySelector, readyText) {
  await page.goto(baseUrl + path, { waitUntil: 'domcontentloaded' })
  await page.locator(readySelector).first().waitFor({ state: 'visible', timeout: 20_000 })
  if (readyText) await page.getByText(readyText, { exact: false }).first().waitFor({ state: 'visible' })
  await settle()
  await page.screenshot({ path: join(output, name), fullPage: false, animations: 'disabled' })
  console.log('[capture] ' + name + ' <- ' + path)
}

await page.goto(baseUrl + '/login', { waitUntil: 'domcontentloaded' })
await page.locator('#login-username').fill(username)
await page.locator('#login-password').fill(password)
await page.getByRole('button', { name: /登录工作台/ }).click()
await page.locator('[data-testid="workspace-page"]').waitFor({ state: 'visible', timeout: 25_000 })
await settle()
await capture('overview.png', '/workspace', '[data-testid="workspace-page"]')
await capture('equipment.png', '/ops/devices', '.ops-page', '设备台账')
await capture('customer.png', '/business-overview', '.ops-page', '统一经营看板')

await context.close()
await browser.close()

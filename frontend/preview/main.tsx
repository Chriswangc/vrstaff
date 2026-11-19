/**
 * preview/main.tsx — 「自主运行」面板的**静态预览**（开发期视觉自证用）
 *
 * ⭐ 为什么要有它: 面板的数据来自真实后端, 而后端要起库、要权限、要登录
 *   ⇒ 想看一眼「真漏斗」与「只读预跑可用性」这两块长什么样, 成本过高。
 *   ⇒ 这里用 **fetch 打桩** 把真实组件 + 真实 token 样式渲染出来:
 *     组件是生产代码, 样式是生产的 CSS, 只有**数据**是夹具。
 *
 * ⚠️ 它不是应用的一部分 —— 不进 index.html, 不参与构建, 只在本地预览时用。
 */

import { createRoot } from 'react-dom/client'
import { ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import 'antd/dist/reset.css'
import '@fontsource-variable/inter'
import '@fontsource-variable/noto-sans-sc'
import '@fontsource-variable/jetbrains-mono'

import '../src/styles/tokens.css'
import '../src/styles/shell.css'
import '../src/styles/office.css'
import '../src/styles/views/chat.css'
import '../src/styles/views/employees.css'
import '../src/styles/views/knowledge.css'
import '../src/styles/views/workforce.css'
import '../src/styles/views/admin.css'
import '../src/styles/views/app.css'
import { buildThemeConfig } from '../src/theme/antdTheme'
import AutonomyPanel from '../src/components/AutonomyPanel'
import { SNAPSHOT_FIXTURE } from './fixture'

/** ⭐ fetch 打桩: 只认观测端点, 其余一律 404。 */
globalThis.fetch = (async (input: RequestInfo | URL) => {
  const url = typeof input === 'string' ? input : input.toString()
  if (url.includes('/observability/autonomy')) {
    return new Response(JSON.stringify(SNAPSHOT_FIXTURE), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }
  return new Response(JSON.stringify({ detail: 'preview: 未打桩' }), {
    status: 404,
    headers: { 'Content-Type': 'application/json' },
  })
}) as typeof fetch

const themeConfig = buildThemeConfig()

createRoot(document.getElementById('root')!).render(
  <ConfigProvider locale={zhCN} theme={themeConfig}>
    <div style={{ padding: 16, background: 'var(--bg-app)', minHeight: '100vh' }}>
      <AutonomyPanel />
    </div>
  </ConfigProvider>,
)

/**
 * VRstaff 前端入口
 * - ConfigProvider / XProvider: 中性灰单主题 (2026-10-29 双模块 IA 重塑)
 * - AntApp: Modal/notification context (AntD v5 必需)
 *
 * ⭐ token 真相源 = tokens.css (经 gen-tokens.mjs 生成 theme/tokens.gen.ts
 *   的 tokens 单表)。AntD 映射工厂在 theme/antdTheme.ts
 *   (独立模块, 便于 tests/themeToggle.test.tsx 直接断言)。
 *
 * ⭐⭐ 2026-10-29: **单主题** —— 没有第二档, 也就没有"切主题"这件事:
 *   没有主题 store 订阅, 没有 [data-theme] 写 DOM, 没有 localStorage 持久化,
 *   没有首帧防闪烁脚本。少一档 = 少一整套"两档必须对齐"的维护面。
 *   推翻记录: specs/ia-restyle-spec.md。
 */

import { createRoot } from 'react-dom/client'
import { ConfigProvider, App as AntApp } from 'antd'
import { XProvider } from '@ant-design/x'
import zhCN from 'antd/locale/zh_CN'
import 'antd/dist/reset.css'
// 自托管可变字体 (离线可跑, 无 CDN 依赖)
// ⭐ S5 design-taste deal (`start.mjs css --palette cool-white-slate --type instrument`):
//   显示/正文拉丁 = Instrument Sans (dealt type)，等宽 = DM Mono；
//   CJK 仍由 Noto Sans SC (思源黑体) 兜底（Instrument Sans 无中文字形）。
//   Inter / JetBrains Mono 保留为后备族（tokens.css 的 font stack 里跟在后面）。
import '@fontsource-variable/instrument-sans'
import '@fontsource/dm-mono/400.css'
import '@fontsource/dm-mono/500.css'
import '@fontsource-variable/inter'
import '@fontsource-variable/noto-sans-sc'
import '@fontsource-variable/jetbrains-mono'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import './styles/tokens.css'
// 全局外壳样式层 (见 styles/shell.css 头部注释)
import './styles/shell.css'
// 视图样式层 (styles/views/*.css): 从内联样式迁移而来, 每个视图一层。
// ⚠️ 必须排在 shell.css / office.css **之后** —— 修饰符规则靠"后导入"赢得同特异性。
import './styles/views/chat.css'
import './styles/views/knowledge.css'
import './styles/views/workforce.css'
import './styles/views/ops.css'
import './styles/views/admin.css'
import './styles/views/app.css'
import './styles/views/settings.css'
// ⭐ 「计划步骤」卡的样式（**共享组件**：任务台 + 员工工作台两处都在用）
//   ⇒ 功能级样式住 styles/ 顶层（与 office.css 同款），不属于任何一个视图。
import './styles/plan-steps.css'
import { buildThemeConfig } from './theme/antdTheme'

function Root() {
  // ⭐ 单主题: 配置是**常量** —— 建一次即可, 不需要订阅任何 store。
  const themeConfig = buildThemeConfig()
  return (
    <ConfigProvider locale={zhCN} theme={themeConfig}>
      <XProvider theme={themeConfig}>
        <AntApp>
          <ErrorBoundary>
            <App />
          </ErrorBoundary>
        </AntApp>
      </XProvider>
    </ConfigProvider>
  )
}

const root = createRoot(document.getElementById('root')!)
root.render(<Root />)

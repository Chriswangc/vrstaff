/**
 * VRstaff 前端入口
 * - ConfigProvider: 暗色单主题 (Linear 风格) —— 吸光黑画布 + 冷蓝强调色
 * - XProvider: AntD X (Bubble/Sender/Conversations/Welcome/ThoughtChain)
 * - AntApp: Modal/notification context (AntD v5 必需)
 *
 * 主题 token 来源: tokens.css CSS 变量。此处只定义 AntD 侧的映射,
 * 两边必须同步改 —— 见 tokens.css 顶部的"单一来源"注释。
 * ⚠️ 暗色是唯一主题, 不存在 lightComponents 分支。
 */

import { createRoot } from 'react-dom/client'
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd'
import { XProvider } from '@ant-design/x'
import zhCN from 'antd/locale/zh_CN'
import 'antd/dist/reset.css'
// 自托管可变字体 (离线可跑, 无 CDN 依赖)
// Outfit = Latin 展示/正文; JetBrains Mono = 数字/代码
// 中文回落系统栈 (PingFang SC / 微软雅黑) —— 理由与"中文展示字体槽位为何
// 目前为空"见 tokens.css 的 --font-display 注释, 别在这里重复承诺一个没加载的字体。
import '@fontsource-variable/outfit'
import '@fontsource-variable/jetbrains-mono'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import './styles/tokens.css'

// 暗色主题 token。色值与 tokens.css 一一对应。
const baseToken = {
  // 冷蓝, 刻意避开 Tailwind blue-500 (#3B82F6)
  colorPrimary: '#4C82D6',
  colorLink: '#4C82D6',
  colorInfo: '#4C82D6',
  colorSuccess: '#34D399',
  colorWarning: '#FBBF24',
  colorError: '#FB7185',

  // 暗色下 AntD 用 colorTextBase 派生 colorText / Secondary / Tertiary。
  // 必须显式设为浅色, 否则 darkAlgorithm 会以深色为基准推出"看不见"的灰。
  colorTextBase: '#F5F5F5',
  // 实心品牌面 (主按钮/头像/开关) 上的文字统一 off-white —— 与
  // tokens.css 的 --text-primary 同值。AntD 默认是纯白 #fff,
  // 全站一起收到 #F5F5F5 (ChatWindow 的 AI 头像字色与此同源)。
  colorTextLightSolid: '#F5F5F5',

  fontFamily:
    "'Outfit Variable', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  fontSize: 13,
  fontSizeLG: 16,
  fontSizeXL: 20,
  fontSizeHeading1: 24,
  fontSizeHeading2: 20,
  fontSizeHeading3: 16,

  // 圆角上限收到 4px (锐利预算)
  borderRadius: 3,
  borderRadiusLG: 4,
  borderRadiusSM: 2,

  controlHeight: 32,
  controlHeightSM: 24,
  controlHeightLG: 40,

  wireframe: false,
}

const components = {
  Layout: {
    siderBg: '#16161A',
    headerBg: '#16161A',
    bodyBg: '#0A0A0A',
    footerBg: '#16161A',
  },
  Menu: {
    itemBg: 'transparent',
    itemSelectedBg: 'rgba(76, 130, 214, 0.14)',
    itemSelectedColor: '#F5F5F5',
    itemHoverBg: '#1E1E22',
    itemHoverColor: '#F5F5F5',
    darkItemBg: 'transparent',
    darkSubMenuItemBg: 'transparent',
    itemBorderRadius: 3,
  },
  Table: {
    headerBg: '#16161A',
    headerColor: '#A8A8B0',
    rowHoverBg: '#1E1E22',
    borderColor: 'rgba(255, 255, 255, 0.10)',
    colorText: '#F5F5F5',
    colorTextSecondary: '#A8A8B0',
  },
  Card: {
    headerBg: '#16161A',
    colorText: '#F5F5F5',
    colorTextDescription: '#A8A8B0',
  },
  Tag: {
    defaultBg: '#26262B',
    defaultColor: '#D4D4D8',
  },
  Modal: {
    contentBg: '#16161A',
    headerBg: '#16161A',
  },
  Drawer: {
    colorBgElevated: '#16161A',
  },
  Tabs: {
    cardBg: '#16161A',
    itemActiveColor: '#9CBEF0',
    itemColor: '#8B8B95',
    itemHoverColor: '#A8A8B0',
    inkBarColor: '#4C82D6',
  },
  Tooltip: {
    colorBgSpotlight: '#26262B',
    colorTextLightSolid: '#F5F5F5',
  },
  Popover: {
    colorBgElevated: '#26262B',
  },
  Dropdown: {
    colorBgElevated: '#16161A',
    controlItemBgHover: '#1E1E22',
  },
  Segmented: {
    trackBg: '#16161A',
    itemSelectedBg: '#26262B',
    itemSelectedColor: '#F5F5F5',
    itemColor: '#8B8B95',
    itemHoverColor: '#A8A8B0',
    itemHoverBg: '#1E1E22',
  },
  Select: {
    colorBgContainer: '#16161A',
    colorBgElevated: '#26262B',
    optionSelectedBg: 'rgba(76, 130, 214, 0.18)',
    optionActiveBg: '#1E1E22',
  },
  Empty: {
    colorTextDescription: '#8B8B95',
  },
  Statistic: {
    titleFontSize: 12,
    contentFontSize: 28,
    colorText: '#F5F5F5',
    colorTextDescription: '#A8A8B0',
  },
  Input: {
    colorBgContainer: '#16161A',
    activeBorderColor: '#4C82D6',
    hoverBorderColor: '#5C8FE0',
  },
  Button: {
    primaryShadow: 'none',
    defaultShadow: 'none',
    fontWeight: 500,
  },
  Skeleton: {
    color: '#1E1E22',
    colorGradientEnd: '#26262B',
  },
}

function Root() {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: baseToken,
        algorithm: antdTheme.darkAlgorithm,
        components,
      }}
    >
      <XProvider>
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

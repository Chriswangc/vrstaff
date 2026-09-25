/**
 * VRstaff 前端入口
 * - ConfigProvider: 极简墨黑 (Linear × Raycast) 主题, Zinc 中性 + 电光蓝 #3B82F6
 * - XProvider: AntD X (Bubble/Sender/Conversations/Welcome/ThoughtChain)
 * - AntApp: Modal/notification context (AntD v5 必需)
 *
 * 主题 token 来源: tokens.css CSS 变量 (亮/暗). 此处只定义不变的品牌色与字号基线.
 * AntD 通过 algorithm 派生暗色中性色, ConfigProvider token 覆盖特定组件.
 */

import { createRoot } from 'react-dom/client'
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd'
import { XProvider } from '@ant-design/x'
import zhCN from 'antd/locale/zh_CN'
import 'antd/dist/reset.css'
// 自托管可变字体 (design-taste: 弃用 Inter; 离线可跑, 无 CDN 依赖)
// Outfit = 展示/正文 Latin; CJK 回落到系统字体; JetBrains Mono = 数字/代码
import '@fontsource-variable/outfit'
import '@fontsource-variable/jetbrains-mono'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import { useThemeStore } from './stores/theme'
import './styles/tokens.css'

// 极简墨黑主题 token (亮/暗共用品牌色与字号, 暗色用 darkAlgorithm 派生中性色)
const baseToken = {
  colorPrimary: '#3B82F6',
  colorLink: '#3B82F6',
  colorInfo: '#3B82F6',
  colorSuccess: '#10B981',
  colorWarning: '#F59E0B',
  colorError: '#F43F5E',

  fontFamily:
    "'Outfit Variable', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  fontSize: 13,
  fontSizeLG: 16,
  fontSizeXL: 20,
  fontSizeHeading1: 24,
  fontSizeHeading2: 20,
  fontSizeHeading3: 16,

  borderRadius: 4,
  borderRadiusLG: 6,
  borderRadiusSM: 3,

  controlHeight: 32,
  controlHeightSM: 24,
  controlHeightLG: 40,

  wireframe: false,
}

// 暗色下 AntD 用 colorTextBase 派生 colorText / colorTextSecondary / colorTextTertiary
// 必须显式设为浅色, 否则 darkAlgorithm 会以深色为基准推出"看不见"的灰
const lightToken = { colorTextBase: '#18181B' }
const darkToken = { colorTextBase: '#FAFAFA' }

const lightComponents = {
  Layout: {
    siderBg: '#FFFFFF',
    headerBg: '#FFFFFF',
    bodyBg: '#FAFAFA',
    footerBg: '#FFFFFF',
  },
  Menu: {
    itemBg: '#FFFFFF',
    itemSelectedBg: '#DBEAFE',
    itemSelectedColor: '#1E40AF',
    itemHoverBg: '#F4F4F5',
    itemHoverColor: '#18181B',
    itemBorderRadius: 4,
  },
  Table: {
    headerBg: '#FAFAFA',
    headerColor: '#71717A',
    rowHoverBg: '#F4F4F5',
    borderColor: '#E4E4E7',
  },
  Card: {
    headerBg: '#FFFFFF',
  },
  Tag: {
    defaultBg: '#F4F4F5',
    defaultColor: '#52525B',
  },
  Button: {
    primaryShadow: 'none',
    defaultShadow: 'none',
    fontWeight: 500,
  },
  Modal: {
    contentBg: '#FFFFFF',
    headerBg: '#FFFFFF',
  },
  Drawer: {
    colorBgElevated: '#FFFFFF',
  },
  Input: {
    activeBorderColor: '#3B82F6',
    hoverBorderColor: '#93C5FD',
  },
  Segmented: {
    trackBg: '#F4F4F5',
    itemSelectedBg: '#FFFFFF',
    itemSelectedColor: '#3B82F6',
  },
  Tabs: {
    cardBg: '#FFFFFF',
    itemActiveColor: '#3B82F6',
    inkBarColor: '#3B82F6',
    itemHoverColor: '#2563EB',
  },
}

const darkComponents = {
  Layout: {
    siderBg: '#18181B',
    headerBg: '#18181B',
    bodyBg: '#09090B',
    footerBg: '#18181B',
  },
  Menu: {
    itemBg: '#18181B',
    itemSelectedBg: '#1E3A5F',
    itemSelectedColor: '#93C5FD',
    itemHoverBg: '#27272A',
    itemHoverColor: '#FAFAFA',
    darkItemBg: '#18181B',
    darkSubMenuItemBg: '#18181B',
    itemBorderRadius: 4,
  },
  Table: {
    headerBg: '#18181B',
    headerColor: '#D4D4D8',          // 表格表头文字提亮一档 (原 A1A1AA)
    rowHoverBg: '#27272A',
    borderColor: '#27272A',
    colorText: '#FAFAFA',             // 表格正文
    colorTextSecondary: '#D4D4D8',
  },
  Card: {
    headerBg: '#18181B',
    colorText: '#FAFAFA',
    colorTextDescription: '#A1A1AA',  // 卡片描述/次要文字
  },
  Tag: {
    defaultBg: '#27272A',
    defaultColor: '#D4D4D8',          // 默认 tag 文字提亮
  },
  Modal: {
    contentBg: '#18181B',
    headerBg: '#18181B',
  },
  Drawer: {
    colorBgElevated: '#18181B',
  },
  Tabs: {
    cardBg: '#18181B',
    itemActiveColor: '#60A5FA',
    itemColor: '#A1A1AA',              // 未选中 tab 文字
    itemHoverColor: '#D4D4D8',
    inkBarColor: '#60A5FA',
  },
  Tooltip: {
    colorBgSpotlight: '#27272A',
    colorTextLightSolid: '#FAFAFA',   // 暗模式下 tooltip 文字接近全白
  },
  Popover: {
    colorBgElevated: '#27272A',
  },
  Dropdown: {
    colorBgElevated: '#18181B',
    controlItemBgHover: '#27272A',
  },
  Segmented: {
    trackBg: '#18181B',
    itemSelectedBg: '#27272A',
    itemSelectedColor: '#FAFAFA',
    itemColor: '#A1A1AA',
    itemHoverColor: '#D4D4D8',
    itemHoverBg: '#27272A',
  },
  Select: {
    colorBgContainer: '#18181B',
    colorBgElevated: '#27272A',
    optionSelectedBg: '#1E3A5F',
    optionActiveBg: '#27272A',
  },
  Empty: {
    colorTextDescription: '#A1A1AA',  // Empty 描述文字 (很常被忽视)
  },
  Statistic: {
    titleFontSize: 12,
    contentFontSize: 28,
    colorText: '#FAFAFA',
    colorTextDescription: '#A1A1AA',
  },
  Input: {
    colorBgContainer: '#18181B',
    activeBorderColor: '#60A5FA',
    hoverBorderColor: '#93C5FD',
  },
  Skeleton: {
    color: '#27272A',
    colorGradientEnd: '#3F3F46',
  },
}

function Root() {
  const mode = useThemeStore((s) => s.mode)
  const isDark = mode === 'dark'

  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: { ...baseToken, ...(isDark ? darkToken : lightToken) },
        algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
        components: isDark ? darkComponents : lightComponents,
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

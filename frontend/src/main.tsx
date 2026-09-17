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
  colorTextBase: '#18181B', // 暗色下由 algorithm 派生

  fontFamily:
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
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
    headerColor: '#A1A1AA',
    rowHoverBg: '#27272A',
    borderColor: '#27272A',
  },
  Card: {
    headerBg: '#18181B',
  },
  Tag: {
    defaultBg: '#27272A',
    defaultColor: '#A1A1AA',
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
    inkBarColor: '#60A5FA',
  },
}

function Root() {
  const mode = useThemeStore((s) => s.mode)
  const isDark = mode === 'dark'

  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: baseToken,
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

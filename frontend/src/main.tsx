/**
 * VRstaff 前端入口
 * - ConfigProvider: 暗色单主题 (Linear 风格) —— 吸光黑画布 + 冷蓝强调色
 * - XProvider: AntD X (Bubble/Sender/Conversations/Welcome/ThoughtChain)
 * - AntApp: Modal/notification context (AntD v5 必需)
 *
 * ⭐ token 真相源 = tokens.css (经 gen-tokens.mjs 生成 theme/tokens.gen.ts)。
 *   本文件的 AntD 映射表是**派生方**: 每个色值都从 tokens.* 取, 不再手抄 hex。
 *   ⚠️ 种子色 (colorPrimary 等) 必须是字面量 hex —— AntD 用它做派色计算,
 *      传 var() 字符串会打断 palette 推导; 所以只取 tokens.css 里的字面量
 *      token, 带 var() 引用的派生 token (textLink/borderFocus) 在这里不适用。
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
import { tokens } from './theme/tokens.gen'

/** '13px' → 13。AntD 的字号/圆角是数字, token 里带 px 单位。 */
const px = (v: string) => parseFloat(v) || 0

// 暗色主题 token —— 全部由 tokens.css 派生
const baseToken = {
  // 冷蓝, 刻意避开 Tailwind blue-500 (#3B82F6)
  colorPrimary: tokens.brand,
  colorLink: tokens.brand,
  colorInfo: tokens.brand,
  colorSuccess: tokens.success,
  colorWarning: tokens.warning,
  colorError: tokens.danger,

  // 暗色下 AntD 用 colorTextBase 派生 colorText / Secondary / Tertiary。
  // 必须显式设为浅色, 否则 darkAlgorithm 会以深色为基准推出"看不见"的灰。
  colorTextBase: tokens.textPrimary,
  // 实心品牌面 (主按钮/头像/开关) 上的文字统一 off-white —— 与
  // tokens.css 的 --text-primary 同值。AntD 默认是纯白 #fff,
  // 全站一起收到 #F5F5F5 (ChatWindow 的 AI 头像字色与此同源)。
  colorTextLightSolid: tokens.textPrimary,

  fontFamily: tokens.fontBody,
  fontSize: px(tokens.textBase),
  fontSizeLG: px(tokens.textLg),
  fontSizeXL: px(tokens.textXl),
  fontSizeHeading1: px(tokens.text2xl),
  fontSizeHeading2: px(tokens.textXl),
  fontSizeHeading3: px(tokens.textLg),

  // 圆角上限收到 4px (锐利预算)
  borderRadius: px(tokens.radiusMd),
  borderRadiusLG: px(tokens.radiusLg),
  borderRadiusSM: px(tokens.radiusSm),

  // 控件高度 tokens.css 未定义 (属 AntD 自身尺度), 保持字面量
  controlHeight: 32,
  controlHeightSM: 24,
  controlHeightLG: 40,

  wireframe: false,
}

const components = {
  Layout: {
    siderBg: tokens.bgSubtle,
    headerBg: tokens.bgSubtle,
    bodyBg: tokens.bgApp,
    footerBg: tokens.bgSubtle,
  },
  Menu: {
    itemBg: 'transparent',
    itemSelectedBg: tokens.brandSoft,
    itemSelectedColor: tokens.textPrimary,
    itemHoverBg: tokens.bgHover,
    itemHoverColor: tokens.textPrimary,
    darkItemBg: 'transparent',
    darkSubMenuItemBg: 'transparent',
    itemBorderRadius: px(tokens.radiusMd),
  },
  Table: {
    headerBg: tokens.bgSubtle,
    headerColor: tokens.textSecondary,
    rowHoverBg: tokens.bgHover,
    borderColor: tokens.borderDefault,
    colorText: tokens.textPrimary,
    colorTextSecondary: tokens.textSecondary,
  },
  Card: {
    headerBg: tokens.bgSubtle,
    colorText: tokens.textPrimary,
    colorTextDescription: tokens.textSecondary,
  },
  Tag: {
    defaultBg: tokens.bgActive,
    defaultColor: tokens.textHigh,
  },
  Modal: {
    contentBg: tokens.bgSubtle,
    headerBg: tokens.bgSubtle,
  },
  Drawer: {
    colorBgElevated: tokens.bgSubtle,
  },
  Tabs: {
    cardBg: tokens.bgSubtle,
    itemActiveColor: tokens.brandText,
    itemColor: tokens.textTertiary,
    itemHoverColor: tokens.textSecondary,
    inkBarColor: tokens.brand,
  },
  Tooltip: {
    colorBgSpotlight: tokens.bgActive,
    colorTextLightSolid: tokens.textPrimary,
  },
  Popover: {
    colorBgElevated: tokens.bgActive,
  },
  Dropdown: {
    colorBgElevated: tokens.bgSubtle,
    controlItemBgHover: tokens.bgHover,
  },
  Segmented: {
    trackBg: tokens.bgSubtle,
    itemSelectedBg: tokens.bgActive,
    itemSelectedColor: tokens.textPrimary,
    itemColor: tokens.textTertiary,
    itemHoverColor: tokens.textSecondary,
    itemHoverBg: tokens.bgHover,
  },
  Select: {
    colorBgContainer: tokens.bgSubtle,
    colorBgElevated: tokens.bgActive,
    // 与 Menu.itemSelectedBg 同语义 (选中项弱品牌底), 统一到 --brand-soft
    optionSelectedBg: tokens.brandSoft,
    optionActiveBg: tokens.bgHover,
  },
  Empty: {
    colorTextDescription: tokens.textTertiary,
  },
  Statistic: {
    titleFontSize: px(tokens.textSm),
    // 28 无对应 token (--text-3xl 是 32), 保持字面量
    contentFontSize: 28,
    colorText: tokens.textPrimary,
    colorTextDescription: tokens.textSecondary,
  },
  Input: {
    colorBgContainer: tokens.bgSubtle,
    activeBorderColor: tokens.brand,
    hoverBorderColor: tokens.brandHover,
  },
  Button: {
    primaryShadow: 'none',
    defaultShadow: 'none',
    fontWeight: 500,
  },
  Skeleton: {
    // ⚠️ token 名在 antd 5.24+ 改过, 旧名仍兼容但每次渲染都打 deprecation 警告:
    //   "Component Token `color` of Skeleton is deprecated. Please use
    //    `gradientFromColor` instead."(colorGradientEnd → gradientToColor)
    //   这条是浏览器级回归的"控制台错误"断言抓出来的 —— 页面看起来完全正常,
    //   只有真渲染一次才看得见, 而这些警告会在 antd 升级后变成真正的失效。
    gradientFromColor: tokens.bgHover,
    gradientToColor: tokens.bgActive,
  },
}

// 主题配置单例: ConfigProvider 与 XProvider 共用同一份
// (XProvider 透传后 Welcome/Prompts/Sender 等 X 组件才继承暗色 token)
export const themeConfig = {
  token: baseToken,
  algorithm: antdTheme.darkAlgorithm,
  components,
}

function Root() {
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

/**
 * theme/antdTheme.ts — AntD/X 主题配置 (中性灰单主题)
 *
 * ⭐ 2026-10-29 双模块 IA 重塑: 从「按 mode 的工厂」回到**单一配置**。
 *   上一轮是 buildThemeConfig(mode), mode 来自 stores/theme.ts, 切主题时
 *   换一份配置 + tokens.css 的 [data-theme="dark"] 块写 DOM 激活。
 *   本轮单主题化后: 没有第二档 ⇒ 没有 mode ⇒ 工厂退化成**一个常量**。
 *
 *   ⭐ 为什么仍然保留这个模块(而不是把配置内联回 main.tsx):
 *     tests/themeToggle.test.tsx 要直接断言工厂输出
 *     (import main.tsx 会渲染整棵应用, 测不起)。
 *
 * ⚠️ 种子色 (colorPrimary 等) 必须是字面量 hex —— AntD 用它做派色计算,
 *    传 var() 字符串会打断 palette 推导; 所以只取 tokens.gen 投影里的
 *    字面量 token, 带 var() 引用的派生 token (textLink/borderFocus) 不适用。
 */

import type { ThemeConfig } from 'antd'
import { theme as antdTheme } from 'antd'
import { tokens } from './tokens.gen'

/** '13px' → 13。AntD 的字号/圆角是数字, token 里带 px 单位。 */
const px = (v: string) => parseFloat(v) || 0

/** 当前(唯一)主题的 AntD/X 映射。色值全部来自 tokens.gen 投影, 不手抄 hex。 */
export function buildThemeConfig(): ThemeConfig {
  const t = tokens

  return {
    token: {
      // 近黑冷灰主色 (2026-10-29); 白字 ≈11:1
      colorPrimary: t.brand,
      colorLink: t.brand,
      colorInfo: t.brand,
      colorSuccess: t.success,
      colorWarning: t.warning,
      colorError: t.danger,

      colorTextBase: t.textPrimary,
      // 实心主色面上的文字
      colorTextLightSolid: t.textInverse,

      fontFamily: t.fontBody,
      fontSize: px(t.textBase),
      fontSizeLG: px(t.textLg),
      fontSizeXL: px(t.textXl),
      fontSizeHeading1: px(t.text2xl),
      fontSizeHeading2: px(t.textXl),
      fontSizeHeading3: px(t.textLg),

      // 圆角: 控件 8px / 卡片 12px (2026-10-29 放宽)
      borderRadius: px(t.radiusMd),
      borderRadiusLG: px(t.radiusLg),
      borderRadiusSM: px(t.radiusSm),

      controlHeight: 32,
      controlHeightSM: 24,
      controlHeightLG: 40,

      wireframe: false,
    },
    algorithm: antdTheme.defaultAlgorithm,
    components: {
      Layout: {
        // 层级: 画布灰 / 面板白
        siderBg: t.bgCanvas,
        headerBg: t.bgCanvas,
        bodyBg: t.bgApp,
        footerBg: t.bgCanvas,
      },
      Menu: {
        itemBg: 'transparent',
        itemSelectedBg: t.brandSoft,
        itemSelectedColor: t.textPrimary,
        itemHoverBg: t.bgHover,
        itemHoverColor: t.textPrimary,
        darkItemBg: 'transparent',
        darkSubMenuItemBg: 'transparent',
        itemBorderRadius: px(t.radiusMd),
      },
      Table: {
        // 表头用凹陷面档 (比卡片深), 不是面板底色
        headerBg: t.bgHover,
        headerColor: t.textSecondary,
        rowHoverBg: t.bgHover,
        borderColor: t.borderDefault,
        colorText: t.textPrimary,
        colorTextSecondary: t.textSecondary,
      },
      Card: {
        headerBg: t.bgHover,
        colorText: t.textPrimary,
        colorTextDescription: t.textSecondary,
      },
      Tag: {
        defaultBg: t.bgActive,
        defaultColor: t.textHigh,
      },
      Modal: {
        contentBg: t.bgCanvas,
        headerBg: t.bgCanvas,
      },
      Drawer: {
        colorBgElevated: t.bgCanvas,
      },
      Tabs: {
        cardBg: t.bgSubtle,
        itemActiveColor: t.brandText,
        itemColor: t.textTertiary,
        itemHoverColor: t.textSecondary,
        inkBarColor: t.brand,
      },
      Tooltip: {
        // tooltip 必须与背景拉开: 深面白字
        colorBgSpotlight: t.bgInverse,
        colorTextLightSolid: t.textInverse,
      },
      Popover: {
        colorBgElevated: t.bgCanvas,
      },
      Dropdown: {
        colorBgElevated: t.bgCanvas,
        controlItemBgHover: t.bgHover,
      },
      Segmented: {
        trackBg: t.bgHover,
        itemSelectedBg: t.bgCanvas,
        itemSelectedColor: t.textPrimary,
        itemColor: t.textSecondary,
        itemHoverColor: t.textPrimary,
        itemHoverBg: t.bgActive,
      },
      Select: {
        colorBgContainer: t.bgCanvas,
        colorBgElevated: t.bgCanvas,
        optionSelectedBg: t.brandSoft,
        optionActiveBg: t.bgHover,
      },
      Empty: {
        colorTextDescription: t.textTertiary,
      },
      Statistic: {
        titleFontSize: px(t.textSm),
        // ⭐ 2026-11-19 批次 UX-v2: 字面量 28 归 token (KPI 数字并入 32px 档)
        contentFontSize: px(t.textStat),
        colorText: t.textPrimary,
        colorTextDescription: t.textSecondary,
      },
      Input: {
        colorBgContainer: t.bgCanvas,
        activeBorderColor: t.brand,
        hoverBorderColor: t.brandHover,
      },
      Button: {
        primaryShadow: 'none',
        defaultShadow: 'none',
        fontWeight: 500,
      },
      Skeleton: {
        gradientFromColor: t.bgHover,
        gradientToColor: t.bgActive,
      },
    },
  }
}

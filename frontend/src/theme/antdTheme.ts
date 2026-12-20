/**
 * ============================================================
 * theme/antdTheme.ts — AntD/X 主题配置 (浅色单主题 · DocCRM 对齐)
 * ============================================================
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
 *
 * ⭐⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-07 · 组件默认长相收口):
 *   此前本文件只映射了 18 种 antd 组件, 而全仓实际用了 **32 种**
 *   ⇒ 14 种组件带着**框架默认长相**出镜 (Alert / Avatar / Badge / Checkbox /
 *     Descriptions / Divider / Form / Slider / Spin / Switch / Typography / Upload …)
 *   ⇒ 且 `boxShadow / boxShadowSecondary / boxShadowTertiary` 三档**没被覆盖**
 *     ⇒ Modal / Drawer / Dropdown / Popover / Tooltip / Table 仍用 antd 默认阴影。
 *
 *   ⇒ 现在:
 *     · {@link ANTD_COMPONENT_TOKEN_MAP} —— 全仓用到的组件**全部**有 token 映射;
 *     · {@link ANTD_COMPONENTS_WITHOUT_TOKENS} —— 少数 antd **没有组件级 token**
 *       的组件 (纯布局/容器), 显式登记 + 写清理由 (不许静默漏网);
 *     · `boxShadow*` 三档取自本项目 `--shadow-xs/sm/md`。
 *   ⇒ 守卫 (tests/antdComponentTokens.test.ts) 扫 `import { X } from 'antd'`
 *     的 X 集合, 要求它 ⊆ 映射集合 —— 新增一个没登记的组件 ⇒ 守卫立刻红。
 */

import type { ThemeConfig } from 'antd'
import { theme as antdTheme } from 'antd'
import { tokens } from './tokens.gen'

/** '13px' → 13。AntD 的字号/圆角是数字, token 里带 px 单位。 */
const px = (v: string) => parseFloat(v) || 0

const t = tokens

/**
 * ⭐⭐⭐ 全仓用到的 antd 组件的 **token 映射**（PRD F-07-a）。
 *
 * ⚠️ 值全部取自 tokens.gen 投影, 不手抄 hex —— 与 `tokens.css` 同一份真相源。
 */
export const ANTD_COMPONENT_TOKEN_MAP = {
  Layout: {
    // ⭐ 2026-12-12 Vibrancy: 顶栏/左栏是**结构性玻璃面**(半透明底色),
    //   blur/saturate 由 shell.css 提供, 底下的中性环境底由 tokens.css
    //   body::before 提供。内容区 bodyBg 仍是不透明 --bg-app ⇒ 正文可读性不变。
    siderBg: t.vibrancyGlass,
    headerBg: t.vibrancyGlass,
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
    headerSortActiveBg: t.bgActive,
    headerSortHoverBg: t.bgActive,
    bodySortBg: t.bgHover,
    rowHoverBg: t.bgHover,
    rowSelectedBg: t.brandSoft,
    rowSelectedHoverBg: t.brandSoftHover,
    rowExpandedBg: t.bgHover,
    borderColor: t.borderDefault,
    colorText: t.textPrimary,
    colorTextSecondary: t.textSecondary,
    cellPaddingBlock: px(t.space2),
    cellPaddingInline: px(t.space3),
  },
  Card: {
    headerBg: t.bgHover,
    colorText: t.textPrimary,
    colorTextDescription: t.textSecondary,
    borderRadiusLG: px(t.radiusLg),
  },
  Tag: {
    defaultBg: t.bgActive,
    defaultColor: t.textHigh,
  },
  Modal: {
    contentBg: t.bgCanvas,
    headerBg: t.bgCanvas,
    footerBg: t.bgCanvas,
    titleColor: t.textPrimary,
    titleFontSize: px(t.textMd),
    modalCloseIconColor: t.textSecondary,
    modalCloseIconHoverColor: t.textPrimary,
  },
  Drawer: {
    colorBgElevated: t.bgCanvas,
    footerPaddingBlock: px(t.space3),
    footerPaddingInline: px(t.space4),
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
    titleMinWidth: px(t.space12),
  },
  Dropdown: {
    colorBgElevated: t.bgCanvas,
    controlItemBgHover: t.bgHover,
    paddingBlock: px(t.space2),
    dropdownEdgeChildPadding: px(t.space2),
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
    paddingBlock: px(t.space1),
  },
  InputNumber: {
    colorBgContainer: t.bgCanvas,
    activeBorderColor: t.brand,
    hoverBorderColor: t.brandHover,
  },
  Progress: {
    defaultColor: t.brand,
    remainingColor: t.bgHover,
  },
  Button: {
    /* ⭐ DocCRM 对齐 (2026-12-21) · 动作按钮规范 (对应 --crm-brand-action-*):
         primary   = 实心品牌蓝 / 白字, hover 与 active **加深**一档
                     (--brand-hover 是调色板的浅一档, 白字只有 3.5:1 ⇒ 不作按钮底);
         secondary = 实底 + 1px 发丝边 + hover 凹陷面;
         两种都不带阴影/渐变 (primaryShadow/defaultShadow = none)。
       ⚠️ 种子色必须字面量取自 tokens.gen —— 传 var() 会打断派色计算。 */
    primaryShadow: 'none',
    defaultShadow: 'none',
    fontWeight: 500,
    primaryBg: t.brand,
    primaryColor: t.textInverse,
    primaryHoverBg: t.brandActive,
    primaryActiveBg: t.brandPressed,
    defaultBg: t.bgCanvas,
    defaultColor: t.textPrimary,
    defaultBorderColor: t.borderDefault,
    defaultHoverBg: t.bgHover,
    defaultHoverBorderColor: t.brandHover,
    defaultHoverColor: t.brandText,
  },
  Skeleton: {
    gradientFromColor: t.bgHover,
    gradientToColor: t.bgActive,
  },
  // ==========================================================
  // 以下为 2026-11-19 批次 UX-v4 (PRD F-07-a) 补齐的映射
  // ==========================================================
  Alert: {
    defaultPadding: `${t.space2} ${t.space3}`,
    withDescriptionPadding: t.space3,
    withDescriptionIconSize: px(t.space5),
  },
  Avatar: {
    containerSize: 32,
    containerSizeSM: 24,
    containerSizeLG: 40,
    textFontSize: px(t.textSm),
    textFontSizeSM: px(t.textXs),
    textFontSizeLG: px(t.textBase),
    iconFontSize: px(t.textBase),
    iconFontSizeSM: px(t.textSm),
    iconFontSizeLG: px(t.textMd),
    groupBorderColor: t.borderDefault,
  },
  Badge: {
    textFontSize: px(t.textXs),
    textFontSizeSM: px(t.textXs),
    badgeTextColor: t.textInverse,
    badgeColor: t.danger,
    badgeColorHover: t.danger,
    badgeShadowSize: 0,
    statusSize: 8,
  },
  Checkbox: {},
  Descriptions: {
    labelBg: t.bgHover,
    labelColor: t.textSecondary,
    titleColor: t.textPrimary,
    titleMarginBottom: px(t.space2),
    itemPaddingBottom: px(t.space3),
    contentColor: t.textPrimary,
    extraColor: t.textSecondary,
  },
  Divider: {
    textPaddingInline: t.space2,
    orientationMargin: 0,
    verticalMarginInline: t.space3,
  },
  Form: {
    labelColor: t.textSecondary,
    labelRequiredMarkColor: t.danger,
    labelFontSize: px(t.textBase),
    labelHeight: px(t.space5),
    labelColonMarginInlineStart: px(t.space2),
    labelColonMarginInlineEnd: px(t.space2),
    itemMarginBottom: px(t.space4),
    inlineItemMarginBottom: px(t.space3),
  },
  List: {
    headerBg: t.bgCanvas,
    footerBg: t.bgCanvas,
    itemPadding: `${px(t.space3)}px ${px(t.space4)}px`,
    itemPaddingSM: `${px(t.space2)}px ${px(t.space3)}px`,
    itemPaddingLG: `${px(t.space4)}px ${px(t.space5)}px`,
    contentWidth: '100%',
    emptyTextPadding: `${px(t.space6)}px 0`,
    metaMarginBottom: px(t.space1),
    avatarMarginRight: px(t.space3),
  },
  Timeline: {
    tailColor: t.borderDefault,
    tailWidth: 2,
    dotBorderWidth: 2,
    dotBg: t.brand,
    itemPaddingBottom: px(t.space4),
  },
  Slider: {
    controlSize: px(t.space3),
    railSize: 4,
    handleSize: 12,
    handleSizeHover: 16,
    handleLineWidth: 2,
    railBg: t.bgHover,
    railHoverBg: t.bgActive,
    trackBg: t.brand,
    trackHoverBg: t.brandHover,
    handleColor: t.brand,
    handleActiveColor: t.brandHover,
    handleActiveOutlineColor: t.brandRing,
  },
  Grid: {},
  Space: {},
  Spin: {
    dotSize: px(t.space3),
    contentHeight: px(t.space6),
  },
  Switch: {
    trackHeight: px(t.space5),
    trackHeightSM: px(t.space4),
    trackMinWidth: px(t.space10),
    trackMinWidthSM: px(t.space7),
    trackPadding: 2,
    handleBg: t.bgCanvas,
    handleShadow: 'none',
    handleSize: px(t.space4),
    handleSizeSM: px(t.space3),
    innerMinMargin: px(t.space2),
    innerMaxMargin: px(t.space3),
    innerMinMarginSM: px(t.space1),
    innerMaxMarginSM: px(t.space2),
  },
  Typography: {
    titleMarginTop: px(t.space2),
    titleMarginBottom: px(t.space2),
  },
  Upload: {
    actionsColor: t.textSecondary,
    pictureCardSize: 96,
  },
  Message: {
    contentBg: t.bgCanvas,
    contentPadding: `${t.space2} ${t.space3}`,
  },
  // 2026-12-21 页面模板 <Pagination> (列表页统一 20 / 50 / 100)
  Pagination: {
    itemActiveBg: t.bgActive,
  },
} as const

/**
 * ⭐⭐ 组件名 → token map 键（少数 antd 组件的 token 键与组件名**不同**）。
 *
 * ⚠️ 只有一处: Col / Row 的 token 键是 `Grid`。
 */
export const ANTD_COMPONENT_TOKEN_KEYS: Record<string, string> = {
  Col: 'Grid',
  Row: 'Grid',
  message: 'Message',
}

/**
 * ⭐⭐⭐ antd **没有组件级 token** 的组件 —— 显式登记 + 写清理由。
 *
 * ⭐⭐ 为什么要有这张表 (而不是"扫到就要求"):
 *   反向守卫的价值在"**不许偷偷长出一个新的默认长相**"。
 *   但有些组件**本来就没有**组件级 token —— 它们是纯布局/容器:
 *     · 栅格 (Col/Row): 只排版, 没有可见外观;
 *     · Space: 只做间距;
 *     · App / ConfigProvider: 上下文注入器, 自身不渲染外观;
 *     · Checkbox: antd v5 的组件 token 是空对象 —— 勾选框的长相由
 *       全局 colorPrimary / borderRadius / controlHeight 决定(本文件已接管)。
 *   ⇒ 这些必须**显式登记 + 写清理由**; 空理由视为无效登记。
 */
export const ANTD_COMPONENTS_WITHOUT_TOKENS: Record<string, string> = {
  ConfigProvider: '主题注入器, antd 没有它的组件级 token; 它自身不渲染可见外观',
  App: 'antd v5 的 App 组件 token 是空对象; 它只提供 message/modal/notification 的上下文',
  Col: 'Col/Row 的 token 键是 Grid 且 Grid 的 token 为空 —— 栅格只排版, 没有可见外观',
  Row: '同 Col',
  Grid: 'antd v5 的 Grid token 是空对象 —— 栅格只排版, 没有可见外观',
  Space: 'antd v5 的 Space token 是空对象 —— 它只做间距, 没有可见外观',
  Checkbox: 'antd v5 的 Checkbox token 是空对象 —— 勾选框长相由全局 colorPrimary/borderRadius/controlHeight 决定(本文件已接管)',
  theme: 'antd 的**主题 API**(algorithm / derivative), 不是可见组件 —— 它没有组件级 token',
}

/** 当前(唯一)主题的 AntD/X 映射。色值全部来自 tokens.gen 投影, 不手抄 hex。 */
export function buildThemeConfig(): ThemeConfig {
  return {
    token: {
      // 品牌蓝 #1769E0 (白字 5.08:1); 链接取加深的 --brand-text (DocCRM 同款)
      colorPrimary: t.brand,
      colorLink: t.brandText,
      colorInfo: t.brand,
      // 状态色取**文字档** (全仓直接作小字用; 图形档在 --risk-*)
      colorSuccess: t.success,
      colorWarning: t.warning,
      colorError: t.danger,
      // 控件描边 (colorBorder) 比发丝边 (colorBorderSecondary) 深一档:
      // 输入框 / 勾选框的边界才看得见, 表格线 / 卡片 / 分隔线仍是发丝边
      colorBorder: t.borderStrong,
      colorBorderSecondary: t.borderDefault,

      colorTextBase: t.textPrimary,
      // 实心主色面上的文字
      colorTextLightSolid: t.textInverse,

      fontFamily: t.fontBody,
      // 阶梯 12/14/16/24/28 (DocCRM): antd 的「大号」档落在 16 (区块标题),
      // 24 给标题, 28 给数字 / 主标题
      fontSize: px(t.textBase),
      fontSizeLG: px(t.textMd),
      fontSizeXL: px(t.textLg),
      fontSizeHeading1: px(t.textXl),
      fontSizeHeading2: px(t.textLg),
      fontSizeHeading3: px(t.textMd),

      // 圆角: 控件 9px / 卡片·弹窗 16px / 小徽章 5px (DocCRM)
      borderRadius: px(t.radiusMd),
      borderRadiusLG: px(t.radiusLg),
      borderRadiusSM: px(t.radiusSm),

      // 控件高度: 中 36 / 大 40 (DocCRM 的 --td-comp-size-m / -l)
      controlHeight: 36,
      controlHeightSM: 24,
      controlHeightLG: 40,

      /**
       * ⭐⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-07-b): 阴影三档被本项目接管。
       *
       * ⚠️ 此前这三档**没被覆盖** ⇒ Modal / Drawer / Dropdown / Popover /
       *   Tooltip / Table 用的是 **antd 默认阴影**（带蓝色调的三层投影）
       *   ⇒ 与本项目"冷黑低透明"的投影语言不是一回事（TEAM.md §3 前端美观第 1 条）。
       */
      boxShadow: t.shadowMd,
      boxShadowSecondary: t.shadowSm,
      boxShadowTertiary: t.shadowXs,

      wireframe: false,
    },
    algorithm: antdTheme.defaultAlgorithm,
    components: ANTD_COMPONENT_TOKEN_MAP as unknown as ThemeConfig['components'],
  }
}

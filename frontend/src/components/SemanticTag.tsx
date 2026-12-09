/**
 * SemanticTag.tsx — 基于 antd Tag 的受控封装 (SPEC: antd-x-restyle-spec.md D3)
 *
 * ⭐ 为什么不直接给 antd Tag 传 color="var(--success)":
 *   antd 对预设色名 (green/red/...) 走内置调色板; 对**其它任何字符串**
 *   (包括 var()) 按"自定义色"处理 —— 反色计算得出深底白字。我们的语义色
 *   本身就是为暗底调校的浅色 (文字色即 token), 套上 antd 的反色逻辑后
 *   变成"白字压浅底", 对比度崩掉 (WorkforceView 的状态列曾就是这么坏的)。
 *
 *   解法: 仍以 antd Tag 为基座 (保留其形状/字号/关闭能力), 但**不传 color**,
 *   改传受控 style —— token 文字色 + color-mix 软底 + --border-default 发丝边。
 *   文字色即 token 本身 (均已过 AA), 对比度天然安全。
 *
 * ⭐ 同时它是一处**防回退闸**: 组件里不出现向 Tag.color 塞 var() 的写法,
 *   新代码要给状态/风险/意图上色时, 正确路径只有 SemanticTag。
 */

import type { CSSProperties, ReactNode } from 'react'
import { forwardRef } from 'react'
import { Tag } from 'antd'
import { cssVars } from '../theme/cssVars'

export interface SemanticTagProps {
  /** 语义色 token 值 (theme/semantic.ts 的输出, 形如 var(--success)) */
  tone: string
  children: ReactNode
  /** 软底透明度百分比; 默认 10 —— 徽标是弱信息, 不抢正文 */
  tintPercent?: number
  /** antd Tag 原生能力透传 (运行状态徽标带图标) */
  icon?: ReactNode
  title?: string
  className?: string
  style?: CSSProperties
  onClick?: () => void
  /**
   * ⭐ 2026-12-09 视觉重构 (批次 3): 形态变体。
   *
   *   'solid' (默认, 现状): 彩边 + 彩字 + 彩底 —— 只留给**需要人立刻注意**的
   *     三类: 待审批 / 失败 / 有降级(或含估算)。一屏里这类东西越少越显眼。
   *
   *   'dot': 6px 色点 + 中性文字, **无底无边** —— 给纯信息标签
   *     (来源 / 角色 / 工具名 / 序号 / 分类 / 相关度)。这类标签只说"是什么",
   *     不需要一块彩色底把读者的眼睛从正文上拉走。
   *
   *   ⚠️ 默认仍是 solid: 不改调用点就不会有任何行为变化 —— 降级是**逐处**的
   *     语义判断, 不是全局开关 (全局换掉会把"待审批"也一起弱化, 那是事故)。
   */
  variant?: 'solid' | 'dot'
}

/**
 * ⭐ 为什么必须 forwardRef:
 *   antd 的 Tooltip(以及任何需要 DOM 节点做定位/测量的组件)拿到子组件后
 *   会找它的 ref。子组件不转发 ref 时, antd 退回 **findDOMNode** ——
 *   React 18 下那是一条弃用警告, 而本项目的跨视图烟测**把控制台警告当失败**
 *   (理由: 页面看起来正常, 但里面在报错)。
 *   症状极隐蔽: 徽标照样显示, 只是控制台多一句
 *   "Warning: findDOMNode is deprecated ..."。
 *   修法是让 SemanticTag 把 ref 转发给 antd Tag(它自己会落到真实 DOM 节点)。
 */
export const SemanticTag = forwardRef<HTMLSpanElement, SemanticTagProps>(
  function SemanticTag(
    { tone, children, tintPercent = 10, icon, title, className, style, onClick, variant = 'solid' },
    ref,
  ) {
    // ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-a): 声明住在样式层
    //   (.fe-semantic, 见 styles/views/app.css), 这里只送运行时才知道的值
    //   (语义色与软底比例)。
    const merged = {
      ...style,
      ...cssVars({ '--fe-tone': tone, '--fe-tint': `${tintPercent}%` }),
    }
    return (
      <Tag
        ref={ref}
        icon={icon}
        title={title}
        className={`fe-semantic${variant === 'dot' ? ' fe-semantic-dot' : ''}${className ? ` ${className}` : ''}`}
        onClick={onClick}
        style={merged}
      >
        {children}
      </Tag>
    )
  },
)

export default SemanticTag

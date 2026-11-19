/**
 * ============================================================
 * shell/RailGroup.tsx — 左栏的分组容器与条目
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑。左栏是**唯一**的导航面:
 *   顶部分组切换器 → 分组 → 条目 → 底部设置区。
 *
 * ⭐ 分组标题的排版纪律 (沿用 2026-10-21 浅色迁移):
 *   中文不吃 uppercase, 给汉字拉开 letter-spacing 只会让字显松散
 *   (那是拉丁字母的排版习惯套到中文上)。所以分组标题是
 *   11px / 0.02em / 次级文字色 + 左侧 2px 竖线做锚, **不加 tracking**。
 */

import type { ReactNode } from 'react'

interface RailGroupProps {
  /**
   * 分组标题。
   *
   * ⚠️ 它同时是分组的 **testid 依据** (`rail-group-<title>`) ⇒
   *   即便标题**不渲染**, 这个字符串也必须留着 ——
   *   "分组存在" 与 "分组标题可见" 是两件事 (见下面的注释)。
   */
  title: string
  collapsed: boolean
  children: ReactNode
  /**
   * ⭐ 2026-11-19 批次 UX-v2 (设计 IA-1 / P0-2): **单条目组不渲染组标题**。
   *   此前组标题「编排」下面压着一个也叫「编排」的条目 —— 纯粹是噪音。
   *   ⇒ 静态单条目组只出条目 (图标 + 注册表文案), 不出组标题。
   */
  hideTitle?: boolean
}

/** 一个左栏分组。折叠态只出内容, 不出标题 (省掉 2px 竖线与文字)。 */
export function RailGroup({ title, collapsed, children, hideTitle }: RailGroupProps) {
  return (
    <section className={`rail-group${collapsed ? ' rail-group-collapsed' : ''}`} data-testid={`rail-group-${title}`}>
      {/* ⭐ 标题单独一个 testid: 分组"存在"(rail-group-工位) 与 分组"标题可见"
          (rail-group-title-工位) 是两件事 —— 折叠态下前者还在、后者退场。
          混用一个 testid 断言, 守卫就分不清自己在守哪一条性质。
          ⭐ 2026-11-19: 单条目组额外退场标题 (hideTitle) —— 但**分组本身**
          仍在 (rail-group-编排 仍可被定位), 只是不出标题。 */}
      {!collapsed && !hideTitle && (
        <h3 className="rail-group-title" data-testid={`rail-group-title-${title}`}>
          {title}
        </h3>
      )}
      <div className="rail-group-body">{children}</div>
    </section>
  )
}

interface RailItemProps {
  label: string
  icon?: ReactNode
  /** 尾部内容 (状态点 / 计数) */
  tail?: ReactNode
  active?: boolean
  collapsed?: boolean
  onClick: () => void
  testId?: string
  title?: string
}

/**
 * 一个左栏条目。
 *
 * ⭐ 用 <button> 而不是 div: 键盘可达 + 原生焦点环, 且 role/aria 由浏览器给。
 *   折叠态只剩图标 ⇒ label 不渲染, 但 title 属性保留 (悬停可见 + 读屏可读)。
 *
 * ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P0-3 / PRD R6·R17): **aria-label 必备**。
 *   折叠态下按钮里**没有文字子节点** ⇒ 只靠 `title` 的话, 部分读屏与
 *   自动化拿不到可访问名 (title 只是兜底来源, 不是规范里的首选) ⇒
 *   折叠态的图标按钮必须是"无名按钮"的高发区。
 *   ⇒ 这里**无条件**补 aria-label (= 条目文案) ⇒ 展开态与折叠态同名。
 */
export function RailItem({
  label,
  icon,
  tail,
  active,
  collapsed,
  onClick,
  testId,
  title,
}: RailItemProps) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-current={active ? 'page' : undefined}
      aria-label={label}
      title={title ?? label}
      className={`rail-item${active ? ' rail-item-active' : ''}${collapsed ? ' rail-item-collapsed' : ''}`}
      onClick={onClick}
    >
      {icon && <span className="rail-item-icon">{icon}</span>}
      {!collapsed && <span className="rail-item-label">{label}</span>}
      {!collapsed && tail && <span className="rail-item-tail">{tail}</span>}
    </button>
  )
}

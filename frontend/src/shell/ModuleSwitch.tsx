/**
 * ============================================================
 * shell/ModuleSwitch.tsx — 左栏顶部的模块切换器
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC R1-Q1「左栏顶部两个入口」)。
 *
 * ⭐ 为什么在左栏而不是顶栏:
 *   ChatGPT 桌面端把导航收在**一条侧栏**里 —— 顶栏只留品牌与用户。
 *   上一轮把六个一级页平铺在顶栏, 加上工位栏与浮动消息面板, 于是
 *   同一个目的地有 4~5 条入口。本轮把顶栏瘦回品牌条, 导航面只剩这一条。
 *
 * ⭐ 为什么是**水平**排布 (2026-10-29 用户要求, 竖排 → 横排):
 *   竖排时两个模块是左栏头部最高的两块, 把下面的分组标题压成了配角;
 *   而且"当前在哪个模块"要靠旁边另一个标题补一句才说得清。
 *   横排之后: 头部一行高, 两个入口一眼扫完, 激活分段自带模块名,
 *   ⇒ 那个"当前模块名"标题就成了纯重复, 一并删掉 (见 ModuleRail)。
 *
 * ⭐ 折叠态 (64px 图标条) 下只出图标 —— 两个模块的图标语义差别足够大
 *   (文件夹 vs 人群), 不靠文字也能分辨。
 *
 * ⭐ 2026-12-15: 知识库模式布局收敛后, 两个模块仍是**并列**的:
 *   知识库模式左栏只留「标准 RAG 知识库 + 设置」, 虚拟员工模式保留
 *   自己的工位/编排/审批/观测分组 —— 切换器必须继续在栏顶可切换。
 */

import { MODULES, type Module } from '../views'

interface ModuleSwitchProps {
  module: Module
  collapsed: boolean
  onModuleChange: (m: Module) => void
}

export default function ModuleSwitch({ module, collapsed, onModuleChange }: ModuleSwitchProps) {
  return (
    <div className="module-switch" role="tablist" aria-label="模块切换">
      {MODULES.map((m) => {
        const Icon = m.icon
        const active = m.id === module
        return (
          <button
            key={m.id}
            type="button"
            role="tab"
            aria-selected={active}
            data-testid={`module-switch-${m.id}`}
            title={m.label}
            className={`module-switch-item${active ? ' module-switch-item-active' : ''}`}
            onClick={() => onModuleChange(m.id)}
          >
            <Icon />
            {!collapsed && <span className="module-switch-label">{m.label}</span>}
          </button>
        )
      })}
    </div>
  )
}

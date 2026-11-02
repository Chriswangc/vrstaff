/**
 * ============================================================
 * TopNav.tsx — 顶部品牌条 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * ┌ VRstaff 品牌位                                          用户菜单 ┐
 *
 * ⭐⭐ 为什么顶栏变空了:
 *   上一轮这里是「品牌 + 六大一级页 + 次级▾ + 主题钮 + 用户」——
 *   一个顶栏扛了两套导航 (页面导航 + 全局操作), 再加上左侧工位栏与
 *   右下浮动消息面板, 同一个目的地有 4~5 条入口。
 *
 *   本轮 (SPEC R4-Q3「顶栏只留品牌 + 用户菜单」):
 *   · 六大一级页按钮 —— **删** (页面导航归左栏的模块切换 + 分组)
 *   · 次级▾ (拓展/管理) —— **删** (移到左栏底部设置区)
 *   · 主题切换钮 —— **删** (单主题, 见 ia-restyle-spec §4.2)
 *   · 品牌位 —— 保留, 点击回"全部员工"(虚拟员工模块的落位)
 *   · 用户菜单 —— 保留
 *
 * 样式层: .topnav-* 类全部在 styles/shell.css (只放类, 色值一律 var())。
 */

import { BrandGlyph } from './BrandMark'
import UserMenu from './UserMenu'
import { useNavigationStore } from '../stores/navigation'

export default function TopNav() {
  const jumpToView = useNavigationStore((s) => s.jumpToView)

  return (
    <header className="topnav" data-testid="topnav">
      {/* 品牌位: 左上角 VRstaff LOGO */}
      <div
        className="topnav-brand"
        onClick={() => jumpToView('employees')}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') jumpToView('employees')
        }}
      >
        <BrandGlyph size={24} />
        <span className="topnav-brand-name">VRstaff</span>
        <span className="topnav-brand-sub">企业知识库智能助手 · 数字员工</span>
      </div>

      <div className="topnav-right">
        <span className="topnav-sep" aria-hidden="true" />
        <UserMenu />
      </div>
    </header>
  )
}

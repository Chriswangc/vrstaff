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
import { defaultViewOf } from '../views'
import { MenuOutlined } from '@ant-design/icons'

interface Props {
  /**
   * ⭐ 2026-11-19 批次 UX-v2 (PRD F-03): 窄屏 (<768px) 时左栏是**覆盖层**,
   *   顶栏因此需要一个**唯一入口** —— 汉堡钮。
   *   ⚠️ 顶栏是品牌条, **不是页头**: 这里加的是"打开左栏"的控件,
   *      不是给画布加一条横贯页头条 (R1/R4「无页头」不动摇)。
   */
  narrow?: boolean
  /** 左栏覆盖层当前是否展开 (决定按钮的无障碍名) */
  railOpen?: boolean
  onToggleRail?: () => void
  /** 当前所在模块与画布，由注册表派生，不在顶栏里另存一份导航状态。 */
  moduleLabel?: string
  contextLabel?: string
}

export default function TopNav({
  narrow = false,
  railOpen = false,
  onToggleRail,
  moduleLabel,
  contextLabel,
}: Props) {
  const jumpToView = useNavigationStore((s) => s.jumpToView)

  /**
   * ⭐⭐ 品牌位落点 —— **单一出处** (2026-11-19 批次 UX-v4 · PRD F-04-c)。
   *
   * 此前这里硬编码 `jumpToView('employees')` ⇒ 品牌位的落点与
   * `views.ts::MODULES` 里「虚拟员工模块的默认画布」(办公室场景) **不一致**
   * ⇒ 同一件事有两套口径: 左栏的模块切换器落办公室, 品牌位落全部员工。
   * ⇒ 现在品牌位也取 `defaultViewOf('workforce')` —— 落点只有一个出处。
   *
   * ⚠️ 为什么不抽成组件内常量再引用: 那只是把字面量换了个地方存,
   *   守卫判"落点 == MODULES[].defaultView"时会失去意义。守卫要判的是
   *   **同一个函数**算出来的结果 (见 tests/brandLanding.test.tsx)。
   *
   * ⭐ 2026-12-15: 知识库与虚拟员工仍是并列模块 (顶部可切换)；
   *   品牌位落点保持原口径 (虚拟员工模块默认画布)。
   */
  const brandLanding = defaultViewOf('workforce')

  return (
    <header className="topnav" data-testid="topnav">
      {/* ⭐ 汉堡入口 (仅窄屏): 左栏在窄屏下是覆盖层, 不常驻 ⇒ 必须有入口 */}
      {narrow && (
        <button
          type="button"
          className="topnav-menu-btn"
          aria-label={railOpen ? '关闭导航菜单' : '打开导航菜单'}
          aria-expanded={railOpen}
          onClick={onToggleRail}
          data-testid="topnav-menu"
        >
          <MenuOutlined />
        </button>
      )}

      {/* 品牌位: 左上角 VRstaff LOGO */}
      <button
        type="button"
        className="topnav-brand"
        onClick={() => jumpToView(brandLanding)}
      >
        <span className="topnav-brand-mark">
          <BrandGlyph size={18} />
        </span>
        <span className="topnav-brand-name">VRstaff</span>
      </button>

      {moduleLabel && contextLabel && (
        <div className="topnav-context" aria-label={`当前位置：${moduleLabel}，${contextLabel}`}>
          <span>{moduleLabel}</span>
          <span className="topnav-context-sep" aria-hidden="true">/</span>
          <strong>{contextLabel}</strong>
        </div>
      )}

      <div className="topnav-right">
        <span className="topnav-sep" aria-hidden="true" />
        <UserMenu />
      </div>
    </header>
  )
}

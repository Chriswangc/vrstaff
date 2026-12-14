/**
 * ============================================================
 * SettingsPage.tsx — 设置页 (知识库模式下的其余功能入口)
 * ============================================================
 *
 * ⭐⭐ 2026-12-15 布局调整:
 *   知识库模式下默认主画布是知识问答(chat)，左栏只留「会话（对话管理）」+
 *   底部「设置」；知识库侧其余功能入口收进本页，按 SETTINGS_GROUPS 声明分组、
 *   可折叠展开。（虚拟员工是与知识库并列的另一个大模块 —— 它在左栏顶部切过去，
 *   工位/编排/审批/观测留在虚拟员工模块自己的左栏里，不在这里。）
 *
 *   · 对话管理（会话列表）回到左栏「会话」分组 ⇒ 设置页不再重复放会话入口。
 *   · 只搬**入口**，不搬功能实现：文档列表、文档与图谱抽屉、
 *     本体、检索配置、拓展、管理全部复用原组件。
 *   · 分组与入口声明住在 views.ts (单一真相源)，这里只负责渲染。
 *   · 可折叠：每组一个原生 <button> 标题（aria-expanded），默认展开。
 *   · 权限：管理入口沿用 canSee('admin', permissions) 的权限码口径。
 */

import { useState } from 'react'
import { DownOutlined, RightOutlined, ToolOutlined } from '@ant-design/icons'
import DocumentRailGroup from '../shell/DocumentRailGroup'
import { useAuthStore } from '../stores/auth'
import { useDrawerStore } from '../stores/drawer'
import {
  DRAWER_LABELS,
  SETTINGS_GROUPS,
  VIEWS,
  canSee,
  viewTitle,
  type View,
} from '../views'

interface Props {
  onNavigate: (v: View) => void
}

export default function SettingsPage({ onNavigate }: Props) {
  const user = useAuthStore((s) => s.user)
  const openDrawer = useDrawerStore((s) => s.open)
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({})

  const toggleGroup = (id: string) => {
    setCollapsedGroups((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  return (
    <div className="settings-page" data-testid="settings-page">
      <div className="settings-page-inner">
        <header className="settings-page-head">
          <h2 className="settings-page-title">{viewTitle('settings')}</h2>
          <p className="settings-page-subtitle">
            知识库模式下的其余功能入口都在这里，按分组折叠展开；功能与原来一致。会话（对话管理）在左侧栏「会话」分组，虚拟员工请从左上角切换到「虚拟员工」模块。
          </p>
        </header>

        {SETTINGS_GROUPS.map((group) => {
          const open = !collapsedGroups[group.id]
          const visibleViews = (group.views ?? []).filter((v) => canSee(v, user?.permissions))
          const drawers = group.drawers ?? []
          const hasEntries =
            !!group.list || visibleViews.length > 0 || drawers.length > 0

          return (
            <section
              key={group.id}
              className="settings-group"
              data-testid={`settings-group-${group.id}`}
            >
              <button
                type="button"
                className="settings-group-toggle"
                aria-expanded={open}
                aria-controls={`settings-group-body-${group.id}`}
                data-testid={`settings-group-toggle-${group.id}`}
                onClick={() => toggleGroup(group.id)}
              >
                {open ? <DownOutlined /> : <RightOutlined />}
                <span className="settings-group-title">{group.title}</span>
                <span className="settings-group-desc">{group.description}</span>
              </button>

              {open && hasEntries && (
                <div className="settings-group-body" id={`settings-group-body-${group.id}`}>
                  {group.list === 'documents' && (
                    <div className="settings-embed">
                      <DocumentRailGroup collapsed={false} />
                    </div>
                  )}

                  {(visibleViews.length > 0 || drawers.length > 0) && (
                    <div className="settings-group-list">
                      {visibleViews.map((v) => {
                        const Icon = VIEWS[v].icon
                        return (
                          <button
                            key={v}
                            type="button"
                            className="settings-entry"
                            data-testid={`settings-entry-${v}`}
                            title={viewTitle(v)}
                            onClick={() => onNavigate(v)}
                          >
                            <span className="settings-entry-icon">
                              <Icon />
                            </span>
                            <span className="settings-entry-label">{VIEWS[v].label}</span>
                          </button>
                        )
                      })}
                      {drawers.map((kind) => (
                        <button
                          key={kind}
                          type="button"
                          className="settings-entry"
                          data-testid={`settings-entry-drawer-${kind}`}
                          onClick={() => openDrawer(kind)}
                        >
                          <span className="settings-entry-icon">
                            <ToolOutlined />
                          </span>
                          <span className="settings-entry-label">{DRAWER_LABELS[kind]}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>
          )
        })}
      </div>
    </div>
  )
}

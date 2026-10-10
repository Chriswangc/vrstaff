/**
 * Sidebar.tsx — 会话历史侧栏 (AntD X `Conversations` 组件外壳)
 *
 * ⭐ SPEC antd-x-restyle-spec D0「X 组件优先」: 会话列表本体回迁 `Conversations`
 *   组件 (9 月迁移后曾回退自绘)。自建仅保留 D0 白名单允许的外围件:
 *   「新建会话」按钮 / 搜索框 / 分页滚动容器 / 重命名弹窗 ——
 *   Conversations 只管列表本体 (items / 分组 / menu / activeKey)。
 *
 * ⭐ 历史 bug 的修复在这里落 (旧迁移 SPEC §1.4 记录):
 *   Conversations 的 menu 回调里会话 key 可能为 null → 曾发出
 *   `DELETE /api/conversations/null`。现在 menu 回调统一走
 *   `const convId = String(item.key ?? '')` + 空值守卫, 纳入 Phase 4 验收。
 *
 * 归属分区: "我的会话" / "其他用户(默认折叠语义 → 分组+计数)" 用
 *   Conversations 的 groupable 表达; 他人对话是敏感内容, 排序永远在后。
 */

import { useMemo, useState, useCallback } from 'react'
import { Button, Input, Empty, Modal, App as AntApp } from 'antd'
import { PlusOutlined, SearchOutlined, DeleteOutlined, EditOutlined } from '@ant-design/icons'
import { Conversations } from '@ant-design/x'
import type { Conversation as XConversation } from '@ant-design/x'
import type { Conversation } from '../stores/conversation'
import { useConversationStore } from '../stores/conversation'
import { useAuthStore } from '../stores/auth'

interface Props {
  conversations: Conversation[]
  activeId: string | null
  onSelect: (id: string) => void
  onCreate: () => void
  onDelete: (id: string) => void
  onRename: (id: string, title: string) => void
}

function formatRelative(iso: string): string {
  if (!iso) return ''
  const diff = Date.now() - new Date(iso).getTime()
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  if (diff < 604_800_000) return `${Math.floor(diff / 86_400_000)} 天前`
  return new Date(iso).toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' })
}

/** 超过这个数量才提示"已加载全部" —— 否则一两页用户看不到滚动条, 提示是噪音 */
const PAGE_HINT = 50

const GROUP_MINE = '我的会话'
const GROUP_OTHERS = '其他用户'

export default function Sidebar({
  conversations,
  activeId,
  onSelect,
  onCreate,
  onDelete,
  onRename,
}: Props) {
  const { modal } = AntApp.useApp()
  const [searchQuery, setSearchQuery] = useState('')
  // 重命名弹窗状态
  const [renameTarget, setRenameTarget] = useState<Conversation | null>(null)
  const [renameTitle, setRenameTitle] = useState('')
  const [renameSaving, setRenameSaving] = useState(false)

  // ============================================================
  // ⭐ 归属分区 (2026-09-29)
  // ============================================================
  // 需求: "明显区分自己的与他人的对话"。数据前提是后端下发的
  // owner_id / owner_name (LEFT JOIN users 带出)。
  //
  // ⚠️ 本地新建的会话没有 owner_id(undefined) —— 判定归属时**必须**按
  //    "缺省即自己"处理, 否则用户刚建的会话会掉进"其他用户"区,
  //    看起来像是别人的。
  const myId = useAuthStore((s) => s.user?.id)
  const isOwn = useCallback(
    (c: Conversation) => !c.owner_id || c.owner_id === myId,
    [myId],
  )

  const filtered = useMemo(() => {
    if (!searchQuery) return conversations
    return conversations.filter((c) =>
      (c.title || '新会话').toLowerCase().includes(searchQuery.toLowerCase()),
    )
  }, [conversations, searchQuery])

  // ⭐ Conversations 数据源: group 字段驱动分区, label 承载两行信息
  //   (标题 + 归属人/时间)。timestamp 供组件按需排序。
  const convItems: XConversation[] = useMemo(
    () =>
      filtered.map((c) => ({
        key: c.id,
        group: isOwn(c) ? GROUP_MINE : GROUP_OTHERS,
        timestamp: new Date(c.updated_at || c.created_at || 0).getTime(),
        label: (
          <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
            <div
              style={{
                fontSize: 'var(--text-base)',
                color: 'var(--text-primary)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                fontWeight: c.id === activeId ? 500 : 400,
              }}
            >
              {c.title || '新会话'}
            </div>
            <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-tertiary)' }}>
              {/* 他人会话额外显示归属人 —— 分区里需要一眼看出是谁的 */}
              {!isOwn(c) && (
                <span style={{ color: 'var(--brand)', marginRight: 6 }}>
                  {c.owner_name || '其他用户'}
                </span>
              )}
              {formatRelative(c.updated_at)}
            </div>
          </div>
        ),
      })),
    [filtered, isOwn, activeId],
  )

  const mineCount = useMemo(() => filtered.filter(isOwn).length, [filtered, isOwn])
  const othersCount = filtered.length - mineCount

  // ⭐ 分页: 滚动到底部加载下一页
  const hasMore = useConversationStore((s) => s.hasMore)
  const loadingMore = useConversationStore((s) => s.loadingMore)
  const loadMore = useConversationStore((s) => s.loadMore)

  const handleListScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget
    // 提前 200px 触发, 否则用户要滚到最底才看到加载, 体感是"卡一下"
    if (el.scrollTop + el.clientHeight >= el.scrollHeight - 200) {
      void loadMore()
    }
  }

  const openRename = (convId: string, title: string) => {
    setRenameTarget({ id: convId, title } as Conversation)
    setRenameTitle(title || '新会话')
  }

  const saveRename = async () => {
    if (!renameTarget || !renameTitle.trim()) return
    setRenameSaving(true)
    try {
      await onRename(renameTarget.id, renameTitle.trim())
      setRenameTarget(null)
    } finally {
      setRenameSaving(false)
    }
  }

  // ============================================================
  // 会话操作菜单 (Conversations menu, 函数形式: 每条会话自己的菜单)
  // ============================================================
  // ⭐ key null 守卫见文件头注释 —— 这是真实发生过的 bug, 不是风格洁癖。
  const conversationMenu = (conv: XConversation) => {
    const convId = String(conv.key ?? '')
    if (!convId) return undefined
    const storeConv = conversations.find((c) => c.id === convId)
    const own = !storeConv || isOwn(storeConv)
    const owner = storeConv?.owner_name || '其他用户'
    const title = storeConv?.title || '新会话'
    return {
      items: [
        { key: 'rename', label: '重命名', icon: <EditOutlined /> },
        { key: 'delete', label: '删除', danger: true, icon: <DeleteOutlined /> },
      ],
      onClick: ({ key }: { key: string }) => {
        if (!convId) return
        if (key === 'delete') {
          // ⭐ 他人会话: 二次确认并**明示归属**。
          //   "删除对话?" 用户可能顺手确认; "删除 Alice 的对话?" 会让他停一下。
          //   这是"保留操作但加强确认"的落点 —— 不剥夺能力, 只让误操作
          //   需要多一次有意识的动作。
          if (own) {
            onDelete(convId)
          } else {
            modal.confirm({
              title: '删除他人对话',
              content: `确定删除「${title}」吗？这是 ${owner} 的对话，删除后无法恢复。`,
              okText: '删除',
              okType: 'danger',
              cancelText: '取消',
              onOk: () => onDelete(convId),
            })
          }
        } else if (key === 'rename') {
          if (own) {
            openRename(convId, title)
          } else {
            modal.confirm({
              title: '重命名他人对话',
              content: `确定重命名 ${owner} 的对话「${title}」吗？`,
              okText: '重命名',
              cancelText: '取消',
              onOk: () => openRename(convId, title),
            })
          }
        }
      },
    }
  }

  return (
    <div
      style={{
        width: 280,
        flexShrink: 0,
        borderRight: '1px solid var(--border-default)',
        background: 'var(--bg-canvas)',
        display: 'flex',
        flexDirection: 'column',
        height: '100%',
        overflow: 'hidden',
      }}
    >
      {/* 顶部: 新建 + 搜索 (D0 白名单: Conversations 只管列表本体) */}
      <div
        style={{
          padding: '12px 12px 8px',
          borderBottom: '1px solid var(--border-subtle)',
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
        }}
      >
        <Button type="primary" icon={<PlusOutlined />} block onClick={onCreate}>
          新建会话
        </Button>
        <Input
          prefix={<SearchOutlined style={{ color: 'var(--text-tertiary)' }} />}
          placeholder="搜索历史会话"
          allowClear
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          size="small"
        />
      </div>

      {/* 会话列表 — Conversations 组件外壳, 外层滚动容器承担分页 */}
      <div style={{ flex: 1, overflow: 'auto' }} onScroll={handleListScroll}>
        {conversations.length === 0 ? (
          <Empty
            description="暂无历史会话"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            style={{ marginTop: 40, color: 'var(--text-tertiary)' }}
          />
        ) : filtered.length === 0 ? (
          <Empty
            description="无匹配结果"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            style={{ marginTop: 40, color: 'var(--text-tertiary)' }}
          />
        ) : (
          <>
            <Conversations
              items={convItems}
              activeKey={activeId ?? undefined}
              onActiveChange={(id) => onSelect(String(id))}
              menu={conversationMenu}
              groupable={{
                // 分组排序: 自己的在前, 他人对话在后 (敏感内容靠后)
                sort: (a, b) => (a === GROUP_MINE ? -1 : b === GROUP_MINE ? 1 : 0),
                title: (group) => (
                  <div className="conv-group-title">
                    {group} ({group === GROUP_MINE ? mineCount : othersCount})
                  </div>
                ),
              }}
            />
            {/* 分页加载状态: 让用户知道还有更多, 而不是列表凭空断掉 */}
            {loadingMore && (
              <div
                style={{
                  padding: '10px 12px',
                  fontSize: 'var(--text-sm)',
                  color: 'var(--text-tertiary)',
                  textAlign: 'center',
                }}
              >
                加载中…
              </div>
            )}
            {!hasMore && conversations.length > PAGE_HINT && (
              <div
                style={{
                  padding: '10px 12px',
                  fontSize: 'var(--text-xs)',
                  color: 'var(--text-tertiary)',
                  textAlign: 'center',
                }}
              >
                已加载全部 {conversations.length} 条
              </div>
            )}
          </>
        )}
      </div>

      {/* 重命名弹窗 — antd Modal (受控), 代替自绘 fixed 定位弹层 */}
      <Modal
        title="重命名会话"
        open={!!renameTarget}
        onCancel={() => setRenameTarget(null)}
        footer={[
          <Button key="cancel" onClick={() => setRenameTarget(null)} disabled={renameSaving}>
            取消
          </Button>,
          <Button
            key="save"
            type="primary"
            loading={renameSaving}
            onClick={saveRename}
            disabled={!renameTitle.trim()}
          >
            保存
          </Button>,
        ]}
      >
        <Input
          value={renameTitle}
          onChange={(e) => setRenameTitle(e.target.value)}
          onPressEnter={saveRename}
          placeholder="输入新的会话名"
        />
      </Modal>
    </div>
  )
}

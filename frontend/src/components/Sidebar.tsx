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

import { useMemo, useState, useCallback, useEffect, useRef } from 'react'
import { Button, Input, Modal, App as AntApp } from 'antd'
import {
  PlusOutlined,
  SearchOutlined,
  DeleteOutlined,
  EditOutlined,
  PushpinOutlined,
} from '@ant-design/icons'
import { Conversations } from '@ant-design/x'
import type { Conversation as XConversation } from '@ant-design/x'
import type { Conversation } from '../stores/conversation'
import { useConversationStore, sortPinnedFirst } from '../stores/conversation'
import { useAuthStore } from '../stores/auth'
import SemanticTag from './SemanticTag'
import PageEmpty from './PageEmpty'
import { cssVars } from '../theme/cssVars'

interface Props {
  conversations: Conversation[]
  activeId: string | null
  onSelect: (id: string) => void
  onCreate: () => void
  onDelete: (id: string) => void
  onRename: (id: string, title: string) => void
  /**
   * ⭐ 2026-12-15: 置顶 / 取消置顶（落库 conversations.pinned）。
   * 只对「我的会话」开放；他人会话不显示置顶项。
   */
  onPin?: (id: string, pinned: boolean) => void
  /**
   * ⭐ 内嵌模式 (2026-10-29 双模块 IA 重塑):
   *   会话历史从对话页的左栏搬进了**应用左栏**的「会话」分组,
   *   所以这里不能再自带 280px 固定宽 + 右边框 —— 那样会在 260px 的
   *   侧栏里溢出, 而且会出现"侧栏里还有一条侧栏"。
   */
  embedded?: boolean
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
  onPin,
  embedded,
}: Props) {
  const { modal } = AntApp.useApp()
  // ⭐⭐⭐ 8-K: 搜索词住在**store**里 —— 搜索改成**服务端**之后,
  //   「翻页带不带 q」「这次请求带什么词」都得知道它 ⇒ 组件私有状态做不到。
  const searchQuery = useConversationStore((s) => s.searchQuery)
  const setSearchQuery = useConversationStore((s) => s.setSearchQuery)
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
    const q = searchQuery.trim().toLowerCase()
    // ⭐ 2026-12-15: 置顶会话恒在最前（无论服务端顺序 / 本地草稿 / 搜索过滤）
    const base = !q
      ? conversations
      : // ⭐⭐⭐ 8-K: 服务端返回的行**已经**按 q 过滤过了(标题, 覆盖全部可见行)
        //   ⇒ 只有**本地草稿**还需要客户端过滤 —— 它还没落库, 服务端不知道它。
        //   ⚠️ 反过来做(对全部行再过滤一次)会把"服务端按**全部可见行**过滤"
        //     的语义降级成"按**已加载的那一页**过滤" ⇒ 回到 8-K 的缺陷态。
        conversations.filter((c) =>
          c.local_draft === true ? (c.title || '新会话').toLowerCase().includes(q) : true,
        )
    return sortPinnedFirst(base)
  }, [conversations, searchQuery])

  // ⭐⭐⭐ 回落文案**带序号** (2026-11-19 批次 UX-v4 · 设计 P1-14)。
  //
  //   此前未命名会话一律显示「新会话」⇒ 一屏里有三条「新会话」时,
  //   用户**分不出哪条是哪条** (点错了才知道), 而这三条长得一模一样。
  //   ⇒ 现在按列表顺序编��: 「新会话 1」/「新会话 2」/「新会话 3」。
  //   ⚠️ 序号只在**无标题**的会话之间递增 (有标题的会话不占号)
  //      ⇒ 编号连续, 不会因为中间夹着一条有标题的会话而跳号。
  const untitledOrdinal = useMemo(() => {
    const m = new Map<string, number>()
    let n = 0
    for (const c of filtered) {
      if (c.title?.trim()) continue
      n += 1
      m.set(c.id, n)
    }
    return m
  }, [filtered])

  // ⭐ Conversations 数据源: group 字段驱动分区, label 承载两行信息
  //   (标题 + 归属人/时间)。timestamp 供组件按需排序。
  const convItems: XConversation[] = useMemo(
    () =>
      filtered.map((c) => ({
        key: c.id,
        group: isOwn(c) ? GROUP_MINE : GROUP_OTHERS,
        timestamp: new Date(c.updated_at || c.created_at || 0).getTime(),
        label: (
          <div className="chat-sidebar-conversation-item">
            <div
              className="chat-sidebar-conversation-title fe-weight" style={cssVars({ '--fe-weight': c.id === activeId ? 500 : 400 })}
            >
              {c.pinned && (
                <span
                  className="chat-sidebar-pin-badge"
                  data-testid="conversation-pin-badge"
                  aria-label="已置顶"
                  title="已置顶"
                >
                  <PushpinOutlined />
                </span>
              )}
              <span className="chat-sidebar-conversation-name">
                {c.title || `新会话 ${untitledOrdinal.get(c.id) ?? ''}`}
              </span>
            </div>
            <div className="chat-sidebar-owner">
              {/* 他人会话额外显示归属人 —— 分区里需要一眼看出是谁的 */}
              {!isOwn(c) && (
                <span className="chat-sidebar-conversation-owner">
                  {c.owner_name || '其他用户'}
                </span>
              )}
              {/* ⭐⭐ D-8: 挂起追问的会话 —— 徽标告诉用户"这条在等你" */}
              {c.pending_interrupt && (
                <SemanticTag
                  tone="var(--warning)"
                  className="conv-pending-tag"
                  title="这个对话在等你补充信息"
                >
                  等你补充
                </SemanticTag>
              )}
              {formatRelative(c.updated_at)}
            </div>
          </div>
        ),
      })),
    [filtered, isOwn, activeId, untitledOrdinal],
  )

  // ============================================================
  // ⭐⭐ D-8: 挂起追问的会话 (2026-10-29)
  // ============================================================
  // 后端的 HITL 语义是"pending ⇒ 下一条消息即 Command(resume)" ⇒
  // 发到**这条会话**的下一条消息会被当成"对追问的补充信息"。
  // ⇒ 这类会话一旦被自动选中, 用户在别处问的任何问题都会被吞掉。
  // ⇒ 侧栏必须让它**可见**: 徽标(哪一条) + 顶部提示(有几条, 去补充)。
  //   否则用户根本不知道有一个对话在等他 —— 那个对话会一直"半死不活"。
  // ⭐⭐⭐ 8-I: 挂起追问的横幅 —— 数字必须是**真总数**, 目标必须**跳得到**。
  //
  //   8-I 探针实测: 挂起会话**可能排在第一页之外**(列表按 updated_at DESC,
  //   分页上限 50) ⇒ 只数已加载的那一页 ⇒ 横幅**整个不出现**
  //   ⇒ 那条对话从此"半死不活" —— 而这个横幅存在的理由正是让它可见。
  const serverPendingCount = useConversationStore((s) => s.pendingCount)
  const serverPendingConversations = useConversationStore((s) => s.pendingConversations)

  const pendingConversations = useMemo(
    () => conversations.filter((c) => c.pending_interrupt),
    [conversations],
  )
  // ⭐ 目标: 优先**已加载列表里**的那条(旧行为逐字保留);
  //   没有 ⇒ 用后端给的摘要第一条(setActive 会把它补进列表, 否则跳过去是空白)。
  const pendingFirst =
    pendingConversations[0] ??
    (serverPendingConversations?.[0]
      ? ({ ...serverPendingConversations[0], messages: [] } as Conversation)
      : undefined)
  // ⭐ 数量: 后端给了就用后端的(**真总数**, 不受分页限制);
  //   后端没升级 ⇒ 退回旧口径(数已加载的那一页), 不崩、不显 NaN。
  const pendingTotal = serverPendingCount ?? pendingConversations.length

  // ⭐ 分页: 滚动到底部加载下一页
  const hasMore = useConversationStore((s) => s.hasMore)
  const loadingMore = useConversationStore((s) => s.loadingMore)
  const loadMore = useConversationStore((s) => s.loadMore)
  // ⭐⭐⭐ 8-H: 后端给的按归属分组的**总条数**(不受分页限制)
  const serverMineCount = useConversationStore((s) => s.mineCount)
  const serverOthersCount = useConversationStore((s) => s.othersCount)
  // 可见会话的**总条数**(分页的另一半) —— 底部提示要用
  const totalVisible = useConversationStore((s) => s.total)
  // ⭐ "已加载 X" = **界面上真的有几条** ⇒ 用 `conversations.length`。
  //   ⭐⭐ 8-I 修正: 补进列表的那条**确实在界面上** ⇒「已加载 51 / 71」是**真话**;
  //     若改用"服务器给了多少行"(50) ⇒ 用户看到 51 条却被告知「已加载 50」
  //     ⇒ 又一处"显示与实际不符"。
  //   ⇒ "服务器给了多少行"那个数只管**翻页游标**(store::serverRowsServed), 不管显示。
  const loadedCount = conversations.length

  // ⭐⭐⭐ 8-H: 分组括号里的数字 —— 它必须等于**它声称的那个集合的真实条数**。
  //
  //   旧写法(错): `filtered.filter(isOwn).length` —— filtered 是**已加载的那一页**
  //   ⇒ 用户有 71 条会话时侧栏写「我的会话 (50)」⇒ 显示与实际不符。
  //
  //   ⭐ 8-K 之后**只有一条口径**: 一律用**后端给的总数**
  //     (mine_count / others_count) —— 后端已经让它**跟着搜索条件走**
  //     (搜「报销」时它就是**命中数**, 不是"已加载页里的命中数")
  //     ⇒ 前端**不再**自己算命中数(那等于把范围缩回"已加载的那一页")。
  //   ⭐ 唯一要自己加的是**本地草稿**(后端还没这一行)。
  const filteredMine = filtered.filter(isOwn).length
  const filteredOthers = filtered.length - filteredMine
  const searching = searchQuery.trim().length > 0
  // 本地草稿: 后端还没这一行 ⇒ 后端的 mine_count 不含它 ⇒ 必须单独加上
  // ⚠️ 8-K: 用 **filtered** 里的草稿数(不是全部草稿) —— 搜索时
  //   不匹配的草稿**不在列表里** ⇒ 也不能算进"命中数"。
  const draftCount = filtered.filter((c) => c.local_draft === true).length
  const mineCount = serverMineCount !== undefined
    ? serverMineCount + draftCount
    : filteredMine
  const othersCount = serverOthersCount !== undefined ? serverOthersCount : filteredOthers

  // ⭐ 2026-12-15 沉浸式会话区: 内嵌态的会话列表不再自带滚动
  //   (`.chat-side-scroll-list` 改为 overflow: visible), 实际滚动发生在
  //   左栏主体 `.module-rail-body` ⇒ 滚动加载更多的监听必须挂在**那个**
  //   滚动容器上, 否则「向下滚动加载更多」会静默失效、第 51 条起永远够不到。
  //   独立形态没有 rail 祖先时回退到列表自身。
  const listRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const list = listRef.current
    if (!list) return
    const scroller = list.closest<HTMLElement>('.module-rail-body') ?? list
    const onScroll = () => {
      // 提前 200px 触发, 否则用户要滚到最底才看到加载, 体感是"卡一下"
      if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 200) {
        void loadMore()
      }
    }
    scroller.addEventListener('scroll', onScroll, { passive: true })
    return () => scroller.removeEventListener('scroll', onScroll)
  }, [loadMore])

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
    const pinned = storeConv?.pinned === true
    return {
      items: [
        // ⭐ 2026-12-15: 置顶 / 取消置顶（仅自己的会话）
        ...(own && onPin
          ? [
              {
                key: 'pin',
                label: pinned ? '取消置顶' : '置顶',
                icon: <PushpinOutlined />,
              },
            ]
          : []),
        { key: 'rename', label: '重命名', icon: <EditOutlined /> },
        { key: 'delete', label: '删除', danger: true, icon: <DeleteOutlined /> },
      ],
      onClick: ({ key }: { key: string }) => {
        if (!convId) return
        if (key === 'pin') {
          if (own) onPin?.(convId, !pinned)
          return
        }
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
      /* ⭐⭐ 2026-11-19 批次 UX-v4 (设计 P1-13 + F-13-a): 两种形态的排版
         从**内联样式**收进样式层 ⇒ 改一次只改一处, 且进得了"内联 ≤ 60 条"的账。
         差别只体现在类上, 不再是两段 style 对象。 */
      className={embedded ? 'side-panel side-panel--embedded' : 'side-panel side-panel--standalone'}
      data-testid={embedded ? 'sidebar-embedded' : 'sidebar-panel'}
    >
      {/* 顶部: 新建 + 搜索 (D0 白名单: Conversations 只管列表本体) */}
      <div
        className="chat-side-section"
      >
        <Button type="primary" icon={<PlusOutlined />} block onClick={onCreate}>
          新建会话
        </Button>
        <Input
          prefix={<SearchOutlined className="fe-icon-tertiary" />}
          placeholder="搜索历史会话"
          allowClear
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          size="small"
        />
      </div>

      {/* ⭐⭐ D-8: 挂起追问提示 —— 点一下直接跳到那条会话去补充。
          放在搜索框下方而不是全局横幅: 它说的是**会话列表里的事**,
          摆在列表正上方, 用户一眼能对上是哪一条。 */}
      {pendingFirst && pendingTotal > 0 && (
        <button
          type="button"
          className="conv-pending-banner"
          data-testid="conversation-pending-banner"
          onClick={() => onSelect(pendingFirst.id)}
          title="跳到等你补充信息的对话"
        >
          <span className="conv-pending-banner-text">
            {pendingTotal > 1
              ? `有 ${pendingTotal} 个对话在等你补充信息`
              : '有 1 个对话在等你补充信息'}
          </span>
          <span className="conv-pending-banner-action">去补充</span>
        </button>
      )}

      {/* 会话列表 — Conversations 组件外壳 (内嵌态不做独立滚动面板, 滚动归左栏主体) */}
      <div className="chat-side-scroll-list" ref={listRef}>
        {/* ⭐⭐⭐ 8-K: **搜索优先**判空。
            旧顺序是「列表为空 ⇒ 暂无历史会话 / 过滤后为空 ⇒ 无匹配结果」;
            而搜索改成服务端之后, 搜一个不存在的词会让**列表本身**变成空
            ⇒ 走到第一条分支 ⇒ 界面说「暂无历史会话」
            ⇒ 用户读作"我的会话全没了" ⇒ **比搜不到更吓人**。
            ⇒ 搜索中一律先判「无匹配结果」。 */}
        {searching && filtered.length === 0 ? (
          <PageEmpty size="panel" description="无匹配结果" />
        ) : conversations.length === 0 ? (
          <PageEmpty size="panel" description="暂无历史会话" />
        ) : filtered.length === 0 ? (
          <PageEmpty size="panel" description="无匹配结果" />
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
                className="chat-sidebar-loading"
              >
                加载中…
              </div>
            )}
            {/* ⭐⭐⭐ 8-H: 「还有更多」必须**说出口**。
                旧写法只在 `!hasMore` 时显示"已加载全部 N 条" ⇒
                **还有更多的时候侧栏一个提示都没有** ⇒
                用户看到 50 条 + 标题「我的会话 (61)」, 完全无从判断
                "那另外 11 条在哪、要不要滚"。
                ⇒ hasMore 时明确写出"已加载 X / Y 条(向下滚动加载更多)"。 */}
            {hasMore && loadedCount >= PAGE_HINT && (
              <div
                className="chat-sidebar-pagination-hint"
                data-testid="conversation-pagination-hint"
              >
                已加载 {loadedCount} / {totalVisible} 条（向下滚动加载更多）
              </div>
            )}
            {!hasMore && loadedCount > PAGE_HINT && (
              <div
                className="chat-sidebar-pagination-hint"
              >
                已加载全部 {loadedCount} 条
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

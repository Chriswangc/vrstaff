/**
 * ============================================================
 * NotificationDrawer.tsx — 通知中心抽屉 (纯通知, 不跳页)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC US-4)。
 *
 * ⭐⭐ 这条是本轮最容易被做错的一条:
 *   上一轮的 MessageDock 是个**聚合面板**, 里面三项全是「跳转入口」
 *   (对话检索 / 待我审批 / 员工动态) —— 点一下就换画布。
 *   本轮用户明确选了「详情走右抽屉」而**没有**选「取消悬浮入口」,
 *   于是浮层保留, 但它的职责从「替你做跳转决定」变成「告诉你有东西等着」:
 *   点 FAB → 抽屉展开通知; 点某一条 → **在抽屉里**展开它的内容,
 *   **不发生任何画布跳转**。
 *
 * ⭐ 数据来源全部是**已有 store 的既有数据** (不新增任何轮询/端点):
 *   · 生成中   ← chat store 的 isStreaming
 *   · 待审批   ← workforce store 的 approvals (pending)
 *   · 员工动态 ← workforce store 的 employees.status
 *   三者都是"已经发生并持久化的事实", 不假装实时 in-flight 工具调用。
 */

import { useEffect, useState } from 'react'
import { Alert, Button, Empty, Space } from 'antd'
import { AuditOutlined, MessageOutlined, TeamOutlined } from '@ant-design/icons'
import SemanticTag from './SemanticTag'
import { UnknownCountBadge } from './CountBadge'
// ⭐ 批次 8-AA: 「员工动态」区段改走**共享判定** —— 名册取不到时
//   不许再说「没有员工在推进任务」(那是把「取不到」演成了「没有」)。
import FetchNotice from './FetchNotice'
import { fetchPhase } from './fetchState'
import { useChatStore } from '../stores/chat'
import { listNotifications, markAllNotificationsRead, markNotificationRead, type NotificationItem } from '../api/notifications'
import {
  useWorkforceStore,
  APPROVAL_LABELS,
  pendingApprovalCount,
  pendingApprovalUnavailable,
} from '../stores/workforce'

export default function NotificationDrawer() {
  const isStreaming = useChatStore((s) => s.isStreaming)
  const employees = useWorkforceStore((s) => s.employees)
  const approvals = useWorkforceStore((s) => s.approvals)
  const loadApprovals = useWorkforceStore((s) => s.loadApprovals)
  // ⭐ 8-O: 取不到待办的三态标志(store 里已备好, 审批中心已在用)
  const approvalsForbidden = useWorkforceStore((s) => s.approvalsForbidden)
  const approvalsLoadError = useWorkforceStore((s) => s.approvalsLoadError)
  // ⭐⭐ 批次 8-AA: 「待批 N」是不是**取不到** —— 它与「没取过」必须可区分
  //   (两个都让数字显示不出来, 但一个无话可说, 一个必须说出来)。
  const approvalsUnavailable = useWorkforceStore(pendingApprovalUnavailable)
  // ⭐⭐ 批次 8-AA: 名册的失败信号 (「员工动态」区段的数据源)
  const rosterError = useWorkforceStore((s) => s.rosterError)
  const loadingRoster = useWorkforceStore((s) => s.loadingRoster)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)

  const [expanded, setExpanded] = useState<string | null>(null)
  const [messages, setMessages] = useState<NotificationItem[]>([])
  // ⭐ 2026-12-21 评审修复: 站内消息取不到要说「取不到」, 不说「暂无站内消息」。
  const [messagesError, setMessagesError] = useState<string | null>(null)

  // 展开时拉一次待审批 —— 收起态不轮询, 不给审批端点加常态压力
  useEffect(() => {
    void loadApprovals()
    void listNotifications()
      .then((res) => { setMessages(res.items); setMessagesError(null) })
      .catch((e) => { setMessages([]); setMessagesError(e instanceof Error ? e.message : String(e)) })
  }, [loadApprovals])

  const pending = approvals.filter((a) => a.status === 'pending')
  // ⭐⭐ 2026-10-31 批次 8-U: 「员工动态」只列**正在推进**的人
  //   (work_state === 'running')。此前列的是 `status === 'busy'`
  //   (有非终态任务) ⇒ 卡在审批闸上的人被列成"在动" ——
  //   而他**就在上面那个「待我审批」区里**(重复 + 说谎)。
  const busy = employees.filter((e) => e.work_state === 'running')
  // ⭐⭐ 批次 8-AA: 「员工动态」区段走**共享判定** ——
  //   名册取不到时 employees 是空的, 但那是「**没取到**」不是「**都没有**」。
  //   ⇒ 以前这里直接说「名册轮询里没有员工在推进任务」⇒ 把故障演成了日常。
  const rosterPhase = fetchPhase({
    loading: loadingRoster,
    error: rosterError,
    count: employees.length,
  })
  // ⭐ 「待我审批」的计数用后端给的**总数** (2026-10-30 批次 8-L):
  //   列表接口 limit=50, 用 approvals.length 会让"待办 137 条"显示成 50 ——
  //   用户以为只剩 50 个, 剩下的永远不被处理。
  // ⭐ 8-P: 这个数是「status 这个集合的总数」⇒ 口径不是 pending 就不显示。
  // ⭐ 8-AA: 「取不到」也不显示数字 —— 它由**问号徽标**单独说(见下)。
  const pendingTotal = useWorkforceStore(pendingApprovalCount)

  return (
    <div className="chat-notification-drawer" data-testid="notification-drawer">
      {/* ---------- 生成中 ---------- */}
      <section>
        <SectionTitle icon={<MessageOutlined />} title="回答生成中" count={isStreaming ? 1 : 0} />
        {isStreaming ? (
          <div className="chat-notification-streaming-note">
            当前这一轮还在流式输出中 —— 生成完会留在会话里，不用守着。
          </div>
        ) : (
          <div className="chat-notification-empty">没有正在生成的回答。</div>
        )}
      </section>

      {/* ---------- 站内消息 (M12) ---------- */}
      <section data-testid="notification-messages">
        <SectionTitle icon={<MessageOutlined />} title="站内消息" count={messages.filter((m) => !m.read_at).length} />
        <Button size="small" disabled={messages.length === 0} onClick={async () => { await markAllNotificationsRead(); setMessages((items) => items.map((m) => ({ ...m, read_at: m.read_at || new Date().toISOString() }))) }}>全部已读</Button>
        {messagesError ? <FetchNotice phase="error" error={messagesError} compact /> : messages.length === 0 ? <div className="chat-notification-empty">暂无站内消息。</div> : messages.map((item) => (
          <button key={item.id} type="button" className="notification-item" onClick={async () => {
            // ⭐ 2026-12-21 评审修复: 标记已读失败不阻塞跳转, 也不再抛未处理拒绝。
            try {
              await markNotificationRead(item.id)
              setMessages((items) => items.map((m) => m.id === item.id ? { ...m, read_at: new Date().toISOString() } : m))
            } catch { /* 标记失败不阻塞跳转 */ }
            if (item.link) window.location.assign(item.link)
          }}>
            <span className="notification-item-title">{item.read_at ? '' : '● '}{item.title}</span>
            <span className="notification-item-desc">{item.body || new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}</span>
          </button>
        ))}
      </section>

      {/* ---------- 待我审批 ---------- */}
      <section>
        <SectionTitle
          icon={<AuditOutlined />}
          title="待我审批"
          count={pendingTotal}
          unknown={approvalsUnavailable}
        />
        {/* ⭐⭐ 取不到待办时**不许**显示空态 (2026-10-30 批次 8-O 补 8-F 的第三个渲染点)。
            背景: 8-F 把「我没权限看」与「没有待办」在**审批中心**那个渲染点上
            分开了(approvalsForbidden / approvalsLoadError 两个 store 标志),
            但通知抽屉是同一份数据的**第三个渲染点**, 它原来只判
            `pending.length === 0` ⇒ editor 点开通知看到「暂无待审批动作。」
            ⇒ **把「我没权限看」演成了「没有待办」**, 审批被静默跳过。
            ⇒ 现在三态与审批中心完全一致。 */}
        {approvalsForbidden ? (
          <div data-testid="notification-approvals-forbidden">
            <Alert
              type="warning"
              showIcon
              message="你没有审批权限"
              description="这不是「没有待办」—— 是你看不到别人的待办。"
            />
          </div>
        ) : approvalsLoadError ? (
          <div data-testid="notification-approvals-load-error">
            <Alert
              type="error"
              showIcon
              message="审批待办加载失败"
              description={approvalsLoadError}
            />
          </div>
        ) : pending.length === 0 ? (
          <div className="chat-notification-empty">暂无待审批动作。</div>
        ) : (
          <ul className="chat-notification-approval-list">
            {pending.map((a) => (
              <li key={a.id}>
                <button
                  type="button"
                  className="notification-item"
                  data-testid={`notification-approval-${a.id}`}
                  onClick={() => setExpanded((cur) => (cur === `a-${a.id}` ? null : `a-${a.id}`))}
                >
                  {/* ⭐ 8-O: 任务**标题**而不是裸 task_id —— 那一串
                      task_1a2b3c4d5e6f7 对读者毫无意义(8-N 同族)。 */}
                  <span className="notification-item-title">{a.task_title ?? a.task_id.slice(0, 12)}</span>
                  <span className="notification-item-desc">
                    {/* ⭐ 8-O: 发起人是**人名**而不是裸 user_id。 */}
                    由 {a.requested_by_name ?? a.requested_by ?? '未知'} 发起 ·{' '}
                    {new Date(a.created_at).toLocaleString('zh-CN', { hour12: false })}
                  </span>
                </button>
                {expanded === `a-${a.id}` && (
                  <div className="notification-detail" data-testid={`notification-approval-detail-${a.id}`}>
                    <div>
                      <span className="notification-detail-key">动作 id</span>
                      <span>{a.action_id}</span>
                    </div>
                    <div>
                      <span className="notification-detail-key">状态</span>
                      {/* ⭐ 8-O: 原始英文枚举 pending/approved/… → 中文。 */}
                      <SemanticTag tone="var(--warning)">{APPROVAL_LABELS[a.status] ?? a.status}</SemanticTag>
                    </div>
                    {a.expires_at && (
                      <div>
                        <span className="notification-detail-key">过期</span>
                        <span>{new Date(a.expires_at).toLocaleString('zh-CN', { hour12: false })}</span>
                      </div>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* ---------- 员工动态 ---------- */}
      <section>
        <SectionTitle icon={<TeamOutlined />} title="员工动态" count={busy.length} />
        {/* ⭐⭐ 批次 8-AA: 名册取不到 ⇒ 说「取不到」, 不说「没有员工在推进任务」 */}
        {rosterPhase === 'error' ? (
          <div data-testid="notification-roster-load-error">
            <FetchNotice
              phase="error"
              error={rosterError}
              onRetry={() => void loadRoster()}
              compact
            />
          </div>
        ) : busy.length === 0 ? (
          <div className="chat-notification-empty">
            {/* ⭐ 8-U: 口径改成"正在推进"(等审批的人在上面的待批区) */}
            名册轮询里没有员工在推进任务 —— 等审批的见上面的待批区。
          </div>
        ) : (
          <ul className="chat-notification-busy-list">
            {busy.map((e) => (
              <li key={e.employee_id} className="notification-item notification-item-static">
                <span className="notification-item-title">{e.display_name}</span>
                <span className="notification-item-desc">正在执行任务</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* ⭐ 8-O: 「取不到」时**不**显示这个总空态 ——
          403 时 approvals 是 []，再叠一句「还没有任何通知」就是把
          「看不到」演成了「没有」。
          ⭐⭐ 8-AA: 名册取不到时也一样挡住 —— 否则「名册挂了」会被读成
          「既没有通知也没有人在动」。 */}
      {!approvalsForbidden && !approvalsLoadError && !rosterError && approvals.length === 0 && employees.length === 0 && (
        <Empty description="还没有任何通知" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      )}
    </div>
  )
}

function SectionTitle({
  icon,
  title,
  count,
  unknown,
}: {
  icon: React.ReactNode
  title: string
  /** ⭐ null = 这个数**不知道**(口径没取到), 与「0」不是一回事 (8-P)。 */
  count: number | null
  /**
   * ⭐⭐ 批次 8-AA: 「**取不到**」(与「没取过」不同 ——
   *   「没取过」无话可说, 「取不到」必须说出来, 否则与「0」不可区分)。
   */
  unknown?: boolean
}) {
  return (
    <div
      className="chat-notification-section-head"
    >
      {icon}
      {title}
      {/* ⭐⭐⭐ 8-AA: 「取不到」**占住数字的位置** ——
          什么都不显示 = 与「真的是 0」不可区分 ⇒ 用户读成"没有待批"。 */}
      {unknown ? (
        <UnknownCountBadge size="small" title="待审批数取不到" />
      ) : count != null && count > 0 ? (
        <SemanticTag tone="var(--warning)">{count}</SemanticTag>
      ) : null}
    </div>
  )
}

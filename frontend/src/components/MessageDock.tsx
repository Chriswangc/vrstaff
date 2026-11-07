/**
 * ============================================================
 * MessageDock.tsx — 右下角通知入口 (2026-10-29 双模块 IA 重塑)
 * ============================================================
 *
 * brief: 固定三栏布局的第四件 —— 右下角浮动消息面板。
 * 收起 = 胶囊 FAB (带未读角标); 展开 = 聚合面板。
 *
 * ⭐⭐ 本轮的核心变化 (SPEC US-4 / R3):
 *   上一轮它是**聚合面板**, 里面三项全是「跳转入口」
 *   (对话检索 / 待我审批 / 员工动态) —— 点一下就换画布, 替用户做了决定。
 *
 *   本轮它降级为**纯通知入口**:
 *   · 点 FAB → 右抽屉展开通知内容 (待审批 / 员工动态 / 流式状态)
 *   · 点某一条 → **在抽屉里**展开它的内容, **不发生任何画布跳转**
 *   ⇒ 浮层保留 (用户明确没选「取消悬浮入口」), 但不再替你导航。
 *
 * ⭐ 数据来源全部是**已有 store 的既有数据** (不新增任何轮询/端点):
 *   · 生成中   ← chat store 的 isStreaming (流式进行时)
 *   · 待审批   ← workforce store 的 approvals (pending) —— 展开时拉一次
 *   · 员工动态 ← workforce store 的 employees.status (30s 名册轮询的副产品)
 *   三者都是"已经发生并持久化的事实", 不假装实时 in-flight 工具调用
 *   (与办公室视图同款纪律)。
 */

import { useCallback, useEffect } from 'react'
import { MessageOutlined } from '@ant-design/icons'
import { useChatStore } from '../stores/chat'
import { useWorkforceStore, pendingApprovalCount, pendingApprovalUnavailable } from '../stores/workforce'
import { useDrawerStore } from '../stores/drawer'
import CountBadge, { UnknownCountBadge } from './CountBadge'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'

export default function MessageDock() {
  const isStreaming = useChatStore((s) => s.isStreaming)
  const employees = useWorkforceStore((s) => s.employees)
  const rosterError = useWorkforceStore((s) => s.rosterError)
  const loadApprovals = useWorkforceStore((s) => s.loadApprovals)

  const drawerKind = useDrawerStore((s) => s.kind)
  const openDrawer = useDrawerStore((s) => s.open)
  const closeDrawer = useDrawerStore((s) => s.close)

  // ⭐⭐ 2026-10-31 批次 8-U: 「正在执行」只数 **work_state === 'running'**。
  //   此前数的是 `status === 'busy'`(有非终态任务) ⇒ WAITING_APPROVAL
  //   也被算进去 ⇒ 一个**卡在审批闸上**的人被说成"正在执行任务" ——
  //   而办公室页明明写着「等审批」(那里把等审批单列成一态)。
  //   ⇒ 两处口径分裂 ⇒ 两处都在说谎。现在统一读**后端同一个判据**。
  const runningCount = employees.filter((e) => e.work_state === 'running').length
  // ⭐ 判据不可信(unknown)的人**不能**被算成"没有人在忙"(8-U 同款纪律:
  //   "算不出来" ≠ "算出来是没有")。
  const unknownStateCount = employees.filter((e) => e.work_state === 'unknown').length
  // ⭐⭐ 批次 8-T: 名册取不到时, 「没有人在忙」是**假的** ——
  //   employees 为空只说明"没取到", 不说明"都没在忙"。
  //   ⇒ 读屏文案必须把两种情况分开 (与办公室页那条 unknown ≠ idle 同款纪律)。
  const rosterPhase = fetchPhase({
    error: rosterError,
    count: employees.length,
  })
  const busyText =
    rosterPhase === 'error'
      ? '名册取不到，不知道有没有员工在执行任务'
      : runningCount > 0
      ? `${runningCount} 名员工正在执行任务`
      : unknownStateCount > 0
      ? '名册状态未知，不知道有没有员工在执行任务'
      : '暂无员工在执行任务'
  // 未读角标: 待审批数 (最需要人介入的事优先暴露); 生成中不打数字
  // ⭐ 用后端给的**总数**而不是这一页的条数 (2026-10-30 批次 8-L):
  //   列表 limit=50, 用 .length 会让角标在待办超过 50 时永久封顶。
  // ⭐ 2026-10-30 批次 8-P: 这个数是「status 这个集合的总数」,
  //   标成「待批」前必须确认口径就是 pending(规则在 store 的纯函数里)。
  // ⭐⭐ 2026-11-02 批次 8-AA: 这里**不许**再兜底成 0 ——
  //   `?? 0` 会把「**算不出来**」变成「**算出来是 0**」:
  //   审批端点挂掉时徽标整枚消失, 与「真的没有待批」**不可区分**
  //   ⇒ 审批被**静默跳过**(探针实测: sup 节点数 = 0, 角标文字 = "")。
  const badgeCount = useWorkforceStore(pendingApprovalCount)
  // ⭐ 8-AA: 「取不到」必须**有话可说** —— 用一枚问号徽标, 不许空着。
  const approvalsUnavailable = useWorkforceStore(pendingApprovalUnavailable)
  // ⭐ 问号徽标的提示语 (领域自己的话, 不说通用的「取不到」)
  const unavailableTitle = '待审批数取不到'

  const open = drawerKind === 'notification'

  const toggle = useCallback(() => {
    if (open) {
      closeDrawer()
      return
    }
    // 展开时拉一次待审批 —— 收起态不轮询, 不给审批端点加常态压力
    void loadApprovals()
    openDrawer('notification')
  }, [open, loadApprovals, openDrawer, closeDrawer])

  // 通知抽屉开着时不显示 FAB —— 抽屉本身就是展开态,
  // 再留一个浮在右下角的图标会压在抽屉上。
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeDrawer()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, closeDrawer])

  // ⭐ 2026-11-07: **任一抽屉**开着都退场, 不止通知 —— FAB(z-index 900)
  //   在文档/图谱/员工/检索配置抽屉(antd Drawer 1000)下面会被整片盖住,
  //   关抽屉又突然弹回; "半隐藏"比"明确退场"更糟 (见 e2e 退场契约同款纪律:
  //   组件 return null, 不是 CSS 遮盖)。
  if (drawerKind) return null

  return (
    <div className="msgdock" data-testid="message-dock">
      <button
        type="button"
        className="msgdock-fab"
        onClick={toggle}
        aria-label="通知"
        data-testid="message-dock-fab"
      >
        {/* ⭐⭐⭐ 批次 8-AA: 「取不到」**占住数字的那个位置** ——
            徽标空着 = 与「真的是 0」不可区分 ⇒ 审批被静默跳过。
            问号是仓库已有的「算不出来」语言 (办公室页 unknown 徽标同款)。 */}
        {approvalsUnavailable ? (
          <UnknownCountBadge size="small" offset={[-2, 2]} title={unavailableTitle}>
            <MessageOutlined style={{ fontSize: 16 }} />
          </UnknownCountBadge>
        ) : (
          <CountBadge count={badgeCount ?? 0} size="small" offset={[-2, 2]}>
            <MessageOutlined style={{ fontSize: 16 }} />
          </CountBadge>
        )}
        <span className="msgdock-fab-label">通知</span>
        {isStreaming && <span className="msgdock-live-dot" data-testid="msgdock-streaming" />}
      </button>
      {/* 忙碌员工数 (角标之外的可读提示, 供读屏与悬停) */}
      <span className="msgdock-sr" aria-live="polite">
        {busyText}
        {/* ⭐ 8-AA: 「取不到」也要让读屏用户听见 —— 角标是个问号, 光看不知道在说什么。 */}
        {approvalsUnavailable ? '待审批数取不到 —— 不是「没有待批」。' : ''}
      </span>
    </div>
  )
}
